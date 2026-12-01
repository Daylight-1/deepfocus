"""检索类工具（给模型看的合同），实现在 `services/agent/toolbox/notes.py`。"""

from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import interrupt
from pydantic import Field

from deepfocus.agent.context import AgentContext
from deepfocus.agent.tools.confirm import parse_decision
from deepfocus.core.exceptions import ToolArgsInvalid, UserCancelled


@tool
async def search_notes(
    query: Annotated[str, Field(min_length=1, max_length=200, description="检索式：用名词短语，别写整句提问")],
    top_k: Annotated[int, Field(ge=1, le=8, description="要几条证据片段，最多 8")] = 6,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """在用户自己的学习笔记里检索相关片段。

    什么时候用：用户问技术概念、要查某篇笔记写了什么、或者你需要引用他自己的笔记来回答。
    什么时候别用：闲聊、或与笔记无关的问题；笔记里没有就直接说没有，不要编。
    返回的是片段不是答案。片段像半句话、缺上下文时，用 fetch_chunk_context 展开后再答。
    """
    return await runtime.context.toolbox.search_notes(query, top_k)


@tool
async def fetch_chunk_context(
    chunk_id: Annotated[int, Field(description="要展开的片段 id，必须来自 search_notes 的返回")],
    window: Annotated[int, Field(ge=0, le=2, description="前后各展开几块，默认 1")] = 1,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """把某个检索片段前后相邻的笔记内容补回来（同一节 / 相邻块）。

    什么时候用：search_notes 的片段像半句话、缺上文，或者里面说「上面那个」「这种写法」而你不知道指什么。
    什么时候别用：片段已经能直接回答问题——展开会吃掉上下文预算；也不要对没搜过的 id 调用。
    """
    return await runtime.context.toolbox.fetch_chunk_context(chunk_id, window)


# ---------------- 笔记 CRUD（2026-11-28） ----------------
# 只读的两个不打扰用户；写/删必须先 interrupt 让人点头（项目规矩：改数据必须确认）。


@tool
async def list_notes(
    limit: Annotated[int, Field(ge=1, le=50, description="最多列几条，默认 20")] = 20,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """列出当前空间的笔记（标题 / 分块数 / 更新时间）。

    什么时候用：用户问"我有哪些笔记""这个空间里都记了什么"，或者你要写/删之前先确认标题。
    什么时候别用：用户要找**内容**——那用 search_notes（这是清单，不是检索）。
    """
    return await runtime.context.toolbox.list_notes(limit)


@tool
async def read_note(
    title: Annotated[str, Field(min_length=1, max_length=200, description="笔记标题，来自 list_notes；不带 .md 也行")],
    max_chars: Annotated[int, Field(ge=500, le=12000, description="最多返回多少字，默认 6000")] = 6000,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """按标题读一篇笔记的**全文**（会截断到 max_chars）。

    什么时候用：用户说"把《XX》这篇读一遍/改一下/总结一下"，而你已经在 list_notes 里确认了标题。
    什么时候别用：只是想找某个话题的内容——search_notes 更合适（按语义找片段）。
    """
    return await runtime.context.toolbox.read_note(title, max_chars)


@tool
async def write_note(
    title: Annotated[str, Field(min_length=1, max_length=200, description="笔记标题（不带 .md）；同名会覆盖")],
    content: Annotated[str, Field(min_length=1, max_length=20000, description="markdown 正文")],
    subject: Annotated[
        str,
        Field(
            default="",
            max_length=30,
            description=(
                "写到当前空间里的哪个科目（用户说「写到物理科目」就填「物理」）；"
                "留空 = 当前对话的科目。只能选当前空间已有科目，不要编"
            ),
        ),
    ] = "",
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """新建或**覆盖**一篇笔记（同名覆盖，不产生第二个版本）；**保存前系统会弹确认卡**。

    什么时候用：用户明确说"记一下/帮我写成笔记/把这段整理成笔记"，并且你已经想好了标题和正文。
    什么时候别用：用户只是聊天或问问题——不要主动往资料库里写东西。
    ⚠️ 用户说"写到物理/写到 LangGraph 科目"时，把科目名填进 `subject`；空间是记忆边界，不能跨空间写。
    ⚠️ 不要先问"要我保存吗"再调工具：确认由系统的确认卡负责。
    ⚠️ 写入会重新切分并向量化（几秒钟），写完立刻能被 search_notes 搜到。
    用户拒绝确认时返回 `status=denied` + `USER_CANCELLED`，别重试同一版。
    """
    title = (title or "").strip()
    content = (content or "").strip()
    if not title or not content:
        return {
            "status": "denied",
            "error": {"code": ToolArgsInvalid.code, "message": "标题和正文都不能为空"},
            "hint": "把标题和正文都写好再调用。",
        }

    try:
        target = await runtime.context.toolbox.resolve_subject(subject)
    except ToolArgsInvalid as exc:
        return {
            "status": "denied",
            "error": {"code": exc.code, "message": str(exc)},
            "hint": "把科目名改成当前空间已有的科目，或者留空用当前对话的科目。",
        }
    subject_name = target["name"] or "当前对话科目"

    meta = await runtime.context.toolbox.note_meta(title)
    verb = "覆盖" if meta["exists"] else "新建"
    raw = interrupt(
        {
            "action": "write_note",
            "title": title,
            "subject": subject_name,
            "question": (
                f"确认{verb}笔记《{title}》吗？"
                f"目标科目：{subject_name}。"
                + (f"现有 {meta['chunks']} 块、{meta['chars']} 字，会被整篇替换。" if meta["exists"] else "")
            ),
            "draft": {
                "title": title,
                "subject": subject_name,
                "exists": meta["exists"],
                "chars": len(content),
                "preview": content[:300],
            },
        }
    )
    kind, reason, _ = parse_decision(raw)
    if kind != "approve":
        return {
            "status": "denied",
            "error": {"code": UserCancelled.code, "message": reason or f"用户取消了{verb}"},
            "hint": "用户没同意写这篇。别重试同一版；要改就按他的意见调整后再提交。",
        }
    # 带上确认那一刻解析出的 subject_id：确认期间科目若被删除/挪走，写入要拒绝，
    # 而不是按名字重新查（重名/改名会让笔记落到另一篇科目下）
    return await runtime.context.toolbox.write_note(
        title, content, subject=subject, resolved=target
    )


@tool
async def delete_note(
    title: Annotated[str, Field(min_length=1, max_length=200, description="要删除的笔记标题，来自 list_notes")],
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """删除一篇笔记（文档 + 分块一起删，**不可恢复**）；**删除前系统会弹确认卡**。

    什么时候用：用户明确说"把《XX》删掉"。
    什么时候别用：用户只是说"这段内容不要了"但还想留着笔记——那应该用 write_note 改内容。
    """
    meta = await runtime.context.toolbox.note_meta(title)
    if not meta["exists"]:
        return {
            "status": "empty",
            "count": 0,
            "hint": f"没有《{title}》这篇。先用 list_notes 确认标题，别猜。",
        }
    raw = interrupt(
        {
            "action": "delete_note",
            "title": title,
            "question": f"确认删除笔记《{title}》吗？删除后无法恢复（共 {meta['chunks']} 块）。",
        }
    )
    kind, reason, _ = parse_decision(raw)
    if kind != "approve":
        return {
            "status": "denied",
            "error": {"code": UserCancelled.code, "message": reason or "用户取消了删除"},
            "hint": "用户拒绝删除。别重试；要删哪篇先问清楚。",
        }
    return await runtime.context.toolbox.delete_note(title)
