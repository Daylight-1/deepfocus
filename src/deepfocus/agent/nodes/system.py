"""系统提示的组装（唯一允许依赖 state / context / tools 的提示词代码）。

为什么独立成模块：`agent/prompts/` 只放纯文本（便于 A/B、便于当资产读），
而拼装要读"今天几号""用户记忆块""有哪些工具"——那是运行时信息。
"""

from deepfocus.agent.context import AgentContext
from deepfocus.agent.nodes.common import today_line
from deepfocus.agent.prompts import (
    AGENT_PROMPT,
    NO_RAG_PROMPT,
    RAG_PROMPT,
    REACT_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
)
from deepfocus.agent.state import ChatState
from deepfocus.agent.tools import ALL_TOOLS


def tool_catalog() -> str:
    """把工具清单压成模型能读的文本。

    从 ALL_TOOLS 生成，**不手写第二份** —— 手写必漂（我们刚因为"文档写 7 个、实际 10 个"吃过亏）。

    ⚠️ 用 `t.args`（LangChain 已经给好的 JSON-schema 片段），**不要**用
    `t.args_schema.model_json_schema()`：工具声明里带 `ToolRuntime` 注入参数，
    自己生成 schema 会抛 `PydanticInvalidForJsonSchema: CallableSchema`（2026-11-27 踩过）。
    """
    lines = []
    for t in ALL_TOOLS:
        props = t.args or {}
        params = ", ".join(
            f"{k}: {v.get('type', 'any')}"
            + (f" = {v['default']!r}" if "default" in v else "")
            for k, v in props.items()
        )
        desc = (t.description or "").strip().splitlines()[0] if t.description else ""
        lines.append(f"- {t.name}({params})  {desc}")
    return "\n".join(lines)


def _prefix(ctx: AgentContext) -> str:
    """今天 + 记忆块（记忆由 service 层编好，agent 不碰 DB）。"""
    memo = (ctx.memory_block or "").strip()
    today = today_line()
    return f"{today}\n\n{memo}\n\n" if memo else f"{today}\n\n"


def _quiz_block(state: ChatState) -> str:
    """用户刚答完一轮卡片：把"题目 / 选择 / 正确答案"作为**系统上下文**喂进来。

    为什么不拼成 HumanMessage：那会变成"用户发的提示词"，污染对话历史。
    系统块只影响本轮。
    """
    fb = state.get("quiz_feedback") or {}
    items = fb.get("items") or []
    if not items:
        return ""
    return (
        "【刚刚的作答（系统记录，不是用户说的话）】\n"
        f"本轮共 {len(items)} 道题，用户已全部作答。\n"
        "请逐题讲评：先一句话给结论，再讲为什么；答错的题指出错在哪；最后总结易错点。\n"
        "不要复述这段系统记录，不要写思考过程。"
    )


def react_system(state: ChatState, ctx: AgentContext) -> str:
    """工具模式的系统提示：今天 + 记忆 + 基础规矩 + ReAct 规则 + 工具清单。

    ⚠️ 2026-11-27 补漏：之前只拼了 REACT_SYSTEM_PROMPT，把 SYSTEM_PROMPT / AGENT_PROMPT
    丢了 —— 那两段里有"通识可以用但必须标明不是笔记内容""空间与科目的用法"等硬规矩。
    """
    quiz = _quiz_block(state)
    return (
        f"{_prefix(ctx)}"
        f"{SYSTEM_PROMPT}\n\n"
        f"{AGENT_PROMPT}\n\n"
        f"{REACT_SYSTEM_PROMPT}\n\n"
        + (f"{quiz}\n\n" if quiz else "")
        + f"可用工具：\n{tool_catalog()}"
    )


def chat_system(state: ChatState, ctx: AgentContext) -> str:
    """旧 RAG 路径（RAG_PREPASS=1，A/B 对照组）的系统提示：检索结果由代码塞进 prompt。"""
    chunks = state.get("retrieved") or []
    if not chunks:
        return f"{SYSTEM_PROMPT}\n\n{NO_RAG_PROMPT}"
    context = "\n\n".join(
        f"[{i}] 《{c['source_name'].split('/')[-1]}》{c['heading']}\n{c['content']}"
        for i, c in enumerate(chunks, 1)
    )
    return f"{SYSTEM_PROMPT}\n\n{RAG_PROMPT.format(context=context)}"