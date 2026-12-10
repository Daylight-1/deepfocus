"""跨轮历史压缩：滚动摘要 + 保留最近几轮原文。

为什么需要：`messages` 在 checkpoint 里跨轮累积，每轮都全量重发。1M 窗口虽然大，
但一轮可能调 4~8 次模型（决策 + 工具回环 + 写答案），TPM 只有 1.2M/分钟；
历史不封顶，迟早会变慢、被限流，甚至 400。压缩把"无限增长"变成"有上限的锯齿"。

设计取舍（2026-11-30）：
  ⭐ **不新增图节点**：在 `dispatch` 入口里做，图形状不变（仍 9 节点 / 2 静态边）
     （`AGENT.md` §5.1 的硬约束；加节点会让图和文档一起漂）。
  ⭐ **只在 `HumanMessage` 边界切**：`AIMessage(tool_calls)` 与对应的 `ToolMessage`
     必须成对；从中间切开会让下一次模型调用 400（`PITFALLS #34` 同源）。
  ⭐ **滚动摘要**：新摘要 = 旧摘要 + 本次被切掉的旧轮，一起喂给模型；
     不这么做，每次只摘一小段，早期的关键约束会被静默丢掉。
  ⭐ **失败降级**：摘要调用失败就退回"更早 N 轮已省略"，照样截断。
     压缩是保护措施，不能因为它自己挂了把整轮打死。
  ⭐ **摘要不进 `messages`**：存 `state["history_summary"]`，由系统提示注入。
     我们的图每次调用自己拼一条 System 消息，塞第二条 system 在部分供应商上会被忽略/报错。
"""

import json
import logging
from dataclasses import dataclass

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)

from deepfocus.agent import llm as llm_module
from deepfocus.agent.prompts import (
    HISTORY_SUMMARY_SYSTEM,
    HISTORY_SUMMARY_USER,
)
from deepfocus.core.config import get_agent_settings
from deepfocus.core.tokens import count_tokens

logger = logging.getLogger(__name__)

# 每条消息的固定开销：role / 分隔符 / 框架包装，实测约 3~4 token。
MESSAGE_OVERHEAD_TOKENS = 4
# 送进摘要的单条消息截断：保留开头足够判断"这条在说什么"。
TRANSCRIPT_PER_MESSAGE_CHARS = 600
# 送进摘要的总字符上限：旧摘要已经把更早的内容接住了，这里只处理"新被切掉的一段"。
TRANSCRIPT_MAX_CHARS = 16_000


def _text(content) -> str:
    """把 message.content 规整成字符串（多模态时只取文本部分）。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "\n".join(parts)
    return "" if content is None else str(content)


def message_tokens(message: BaseMessage) -> int:
    """单条消息的估算 token：正文 + tool_calls 的 JSON + 固定开销。"""
    total = MESSAGE_OVERHEAD_TOKENS + count_tokens(_text(message.content))
    tool_calls = getattr(message, "tool_calls", None) or []
    if tool_calls:
        # 工具参数是 JSON，也占输入 token；漏算会在"参数很长"的工具上低估
        total += count_tokens(json.dumps(tool_calls, ensure_ascii=False))
    return total


def messages_tokens(messages: list[BaseMessage]) -> int:
    return sum(message_tokens(m) for m in messages)


@dataclass(frozen=True)
class TrimPlan:
    """一次压缩要切掉哪些消息、留下哪些。"""

    cut: int
    dropped: list[BaseMessage]
    kept: list[BaseMessage]


def plan_trim(
    messages: list[BaseMessage],
    *,
    max_tokens: int,
    keep_turns: int,
) -> TrimPlan | None:
    """算"从哪切"：只按 `HumanMessage` 边界切整轮，返回要删的旧消息。

    返回 None 表示不用压（没超预算 / 轮数不够 / 没有可切的旧轮）。
    """
    if not messages or messages_tokens(messages) <= max_tokens:
        return None

    starts = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if len(starts) <= 1:
        # 只有当前这一轮：压缩管不了"单轮自己就超长"，那是工具预算的职责
        return None

    # 后缀和：suffix[i] = 从 i 开始到结尾的 token 数（避免 while 里反复全量数）
    sizes = [message_tokens(m) for m in messages]
    suffix = [0] * (len(messages) + 1)
    for i in range(len(messages) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + sizes[i]

    idx = max(0, len(starts) - max(1, keep_turns))
    # 保留段仍超预算 → 再往后切（最多切到只剩最后一轮）
    while idx < len(starts) - 1 and suffix[starts[idx]] > max_tokens:
        idx += 1

    cut = starts[idx]
    if cut <= 0:
        return None
    return TrimPlan(cut=cut, dropped=messages[:cut], kept=messages[cut:])


def _transcript(messages: list[BaseMessage]) -> str:
    """把被切掉的旧轮压成可读文本（单条截断、总量截尾）。

    为什么总量取尾部：更早的内容已经在上一次摘要里了，这次只需要把"新切掉的"
    接上；截头会正好丢掉离现在最近的那几轮。
    """
    lines: list[str] = []
    for m in messages:
        if isinstance(m, HumanMessage):
            role = "用户"
        elif isinstance(m, ToolMessage):
            role = f"工具[{m.name or '?'}]"
        elif isinstance(m, AIMessage):
            role = "助手"
        else:
            role = "系统"

        text = _text(m.content).strip()
        if isinstance(m, AIMessage) and m.tool_calls:
            names = ", ".join(str(tc.get("name") or "?") for tc in m.tool_calls)
            text = f"{text}（调用工具：{names}）".strip()
        if not text:
            continue
        lines.append(f"{role}：{text[:TRANSCRIPT_PER_MESSAGE_CHARS]}")

    joined = "\n".join(lines)
    return joined[-TRANSCRIPT_MAX_CHARS:]


async def _summarize(
    model,
    *,
    previous: str,
    dropped: list[BaseMessage],
    max_chars: int,
) -> str:
    """调一次模型，把"旧摘要 + 新切掉的旧轮"滚成新摘要。"""
    prompt = HISTORY_SUMMARY_USER.format(
        previous=previous or "（无）",
        transcript=_transcript(dropped),
    )
    resp = await model.ainvoke(
        [
            SystemMessage(content=HISTORY_SUMMARY_SYSTEM),
            HumanMessage(content=prompt),
        ]
    )
    summary = _text(getattr(resp, "content", "")).strip()
    if not summary:
        raise ValueError("摘要模型返回空内容")
    return summary[:max_chars]


def _dropped_turns(messages: list[BaseMessage]) -> int:
    return sum(1 for m in messages if isinstance(m, HumanMessage))


async def compact_if_needed(state, ctx) -> dict:
    """超预算就压缩；返回要合并进图的 state update。

    `ctx` 是 `AgentContext`：用 `ctx.llm`（BYOK 的用户模型）或服务端默认模型来写摘要。
    """
    settings = get_agent_settings()
    messages: list[BaseMessage] = state.get("messages") or []
    plan = plan_trim(
        messages,
        max_tokens=settings.history_max_tokens,
        keep_turns=settings.history_keep_turns,
    )
    if plan is None:
        return {}

    previous = (state.get("history_summary") or "").strip()
    turns = _dropped_turns(plan.dropped)
    model = getattr(ctx, "llm", None) or llm_module.get_chat_model()

    try:
        summary = await _summarize(
            model,
            previous=previous,
            dropped=plan.dropped,
            max_chars=settings.history_summary_max_chars,
        )
    except Exception:  # noqa: BLE001 —— 摘要失败不能把整轮打死
        logger.warning("历史摘要失败，退化为截断", exc_info=True)
        note = f"（更早的 {turns} 轮对话因上下文过长已省略）"
        summary = f"{previous}\n{note}".strip()

    removed = [RemoveMessage(id=m.id) for m in plan.dropped if getattr(m, "id", None)]
    if len(removed) != len(plan.dropped):
        # 没有 id 就没法 RemoveMessage；宁可这次不压，也不能留半截（tool_calls 会成孤儿）
        logger.warning("历史压缩跳过：有消息缺少 id")
        return {}

    logger.info(
        "历史压缩：%d 条消息 / %d 轮 → 摘要 %d 字",
        len(plan.dropped),
        turns,
        len(summary),
    )
    return {"messages": removed, "history_summary": summary}
