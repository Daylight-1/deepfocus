"""系统提示的组装（唯一允许依赖 state / context / tools 的提示词代码）。

为什么独立成模块：`agent/prompts/` 只放纯文本（便于 A/B、便于当资产读），
而拼装要读"今天几号""用户记忆块""有哪些工具"——那是运行时信息。
"""

from deepfocus.agent.context import AgentContext
from deepfocus.agent.nodes.common import today_line
from deepfocus.agent.prompts import (
    AGENT_PROMPT,
    HISTORY_CONTEXT,
    NO_RAG_PROMPT,
    RAG_PROMPT,
    REACT_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
)
from deepfocus.agent.state import ChatState
from deepfocus.agent.task import TaskSpec, render_task_spec
from deepfocus.agent.taskplan import render_task_steps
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


def _task_block(state: ChatState) -> str:
    data = state.get("task_spec")
    if not data:
        return ""
    try:
        return render_task_spec(TaskSpec.model_validate(data))
    except Exception:  # noqa: BLE001
        return ""


def _prefix(ctx: AgentContext, state: ChatState) -> str:
    """今天 + 历史摘要 + 记忆块 + 任务合同（记忆/合同由服务层/初始化备好）。"""
    parts = [today_line()]
    summary = (state.get("history_summary") or "").strip()
    if summary:
        parts.append(HISTORY_CONTEXT.format(summary=summary).strip())
    memo = (ctx.memory_block or "").strip()
    if memo:
        parts.append(memo)
    task = _task_block(state)
    if task:
        parts.append(task)
    steps = render_task_steps(state.get("task_steps") or [])
    if steps:
        parts.append(steps)
    failures = [str(x) for x in (state.get("accept_failures") or []) if str(x).strip()]
    if failures:
        parts.append("【上次验收未通过】\n" + "\n".join(f"- {x}" for x in failures[:5]))
    return "\n\n".join(parts) + "\n\n"


def react_system(state: ChatState, ctx: AgentContext) -> str:
    """工具模式的系统提示：今天 + 记忆 + 基础规矩 + ReAct 规则 + 工具清单。

    ⚠️ 2026-11-27 补漏：之前只拼了 REACT_SYSTEM_PROMPT，把 SYSTEM_PROMPT / AGENT_PROMPT
    丢了 —— 那两段里有"通识可以用但必须标明不是笔记内容""空间与科目的用法"等硬规矩。
    """
    return (
        f"{_prefix(ctx, state)}"
        f"{SYSTEM_PROMPT}\n\n"
        f"{AGENT_PROMPT}\n\n"
        f"{REACT_SYSTEM_PROMPT}\n\n"
        + f"可用工具：\n{tool_catalog()}"
    )


def chat_system(state: ChatState, ctx: AgentContext) -> str:
    """旧 RAG 路径（RAG_PREPASS=1，A/B 对照组）的系统提示：检索结果由代码塞进 prompt。"""
    # 压缩只发生在 dispatch，旧路径也要能接住摘要（否则切掉的旧轮就真丢了）
    summary = (state.get("history_summary") or "").strip()
    prefix = f"{HISTORY_CONTEXT.format(summary=summary).strip()}\n\n" if summary else ""
    chunks = state.get("retrieved") or []
    if not chunks:
        return f"{prefix}{SYSTEM_PROMPT}\n\n{NO_RAG_PROMPT}"
    context = "\n\n".join(
        f"[{i}] 《{c['source_name'].split('/')[-1]}》{c['heading']}\n{c['content']}"
        for i, c in enumerate(chunks, 1)
    )
    return f"{prefix}{SYSTEM_PROMPT}\n\n{RAG_PROMPT.format(context=context)}"
