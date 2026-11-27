"""工具执行后的记账节点：收引用 + 判预算。**不判断"答案好不好"。**"""

import json
from typing import Literal

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent.context import AgentContext
from deepfocus.agent.nodes.common import CITE_TOOLS, MAX_TOOL_ROUNDS
from deepfocus.agent.state import ChatState


def current_turn(messages: list) -> list:
    """只取"本轮"的消息（最后一条 HumanMessage 之后）。

    为什么要切：`state["messages"]` 是跨轮累积的（checkpoint 一直活着），而 `dispatch` 每轮都会把
    `cited_chunks` 清零。如果拿全部 messages 去收引用，上一轮 ToolMessage 里的块会被重新捞回来 ——
    实测第 2 轮 `cited = [11, 12]`（期望只有本轮那一块），前端就会显示上一轮的引用。
    """
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i + 1:]
    return messages


def merge_cited(existing: list[dict], messages: list) -> list[dict]:
    """把本轮 ToolMessage 里的 chunk 合并进引用列表（按 chunk_id 去重、按 cite 排序）。"""
    seen = {c["chunk_id"] for c in existing}
    out = list(existing)
    for msg in messages:
        if not isinstance(msg, ToolMessage) or msg.name not in CITE_TOOLS:
            continue
        if not isinstance(msg.content, str):
            continue
        try:
            body = json.loads(msg.content)
        except json.JSONDecodeError:
            continue
        if body.get("status") != "ok":
            continue
        for c in body.get("chunks") or []:
            cid = c.get("chunk_id")
            if cid is None or cid in seen:
                continue
            seen.add(cid)
            out.append({
                "chunk_id": cid,
                # cite：模型正文里的 [n] 靠它对应到这条资料（工具分配的本轮唯一编号）
                "cite": c.get("cite"),
                "source_name": c.get("source_name") or "",
                "heading": c.get("heading") or "",
                "score": round(float(c.get("score") or 0.0), 4),
                "content": c.get("content") or "",
                "backfilled": bool(c.get("backfilled")),
            })
    # 按 cite 排序：并发调工具时返回顺序不定，编号顺序才是模型看到/引用的顺序
    out.sort(key=lambda x: (x.get("cite") is None, x.get("cite") or 0))
    return out


def after_tools(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["chat_model", "fallback"]]:
    """收本轮引用 → 推 sources；判两道预算闸。

    两道闸（任一成立就去 fallback）：
      ① `remaining_steps <= 2` —— 安全闸，防撞 LangGraph 的 recursion_limit 抛异常
      ② `tool_rounds >= MAX_TOOL_ROUNDS` —— 产品闸，防"查了还想查"烧穿额度

    ⚠️ 它**不知道答案好不好**。"还要不要继续查"是模型下一轮自己决定的 ——
    这是 agent 与 workflow 的分界，别在这里塞"是否达到预期"的判据。
    """
    rounds = state.get("tool_rounds", 0) + 1
    before = state.get("cited_chunks") or []
    cited = merge_cited(before, current_turn(state["messages"]))
    update = {"tool_rounds": rounds, "cited_chunks": cited}

    if state["remaining_steps"] <= 2:
        return Command(update=update, goto="fallback")
    if rounds >= MAX_TOOL_ROUNDS:
        return Command(update=update, goto="fallback")
    if len(cited) > len(before):
        runtime.stream_writer({"type": "sources", "items": cited})   # 引用先于正文到达
    return Command(update=update, goto="chat_model")