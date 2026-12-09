"""工具执行后的记账节点：收引用 + 判预算。**不判断"答案好不好"。**"""

import json
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent.context import AgentContext
from deepfocus.agent.nodes.common import CITE_TOOLS, MAX_TOOL_ROUNDS
from deepfocus.agent.state import ChatState
from deepfocus.agent.supervisor import append_signatures, supervisor_reasons
from deepfocus.agent.taskplan import advance_steps, successful_tool_names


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


def latest_tool_batch(messages: list) -> list:
    """只取"最近一批"工具结果。

    `after_tools` 用它判断"这一轮有没有出题"。
    ⚠️ 不能用 `current_turn()`：讲解轮没有新的 HumanMessage，那样会把**上一轮**的
    `create_questions` 结果也算进来 → 同一条回复弹两张卡片（实测）。
    """
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            return messages[i + 1:]
    return messages[-4:]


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


def saved_plan_id(messages: list) -> int:
    """从本批工具结果里取 `save_plan` 刚写进去的 plan_id（没有就 0）。

    为什么需要它（2026-12-09）：验收原来用 `list_plans()[0]`（"最近一份"）近似判断
    "用户要的计划存好了没"，但保存的可能不是最新一周、也可能另一个科目有更新的计划 ——
    验收会拿错对象，给出假通过/假失败。工具已经返回了真实 plan_id，验收就该按 id 查。
    """
    for msg in messages:
        if not isinstance(msg, ToolMessage) or msg.name != "save_plan":
            continue
        if not isinstance(msg.content, str):
            continue
        try:
            body = json.loads(msg.content)
        except json.JSONDecodeError:
            continue
        pid = body.get("plan_id")
        if body.get("status") == "ok" and pid:
            try:
                return int(pid)
            except (TypeError, ValueError):
                continue
    return 0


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
    turn = current_turn(state["messages"])
    cited = merge_cited(before, turn)
    # `quiz_feedback` **不在这里清**：讲解轮"先出题→再写讲解"，
    # 写讲解时 `write_answer` 还要用它。普通聊天轮由 `chat_stream` 显式传空覆盖。
    update = {"tool_rounds": rounds, "cited_chunks": cited}
    signatures = append_signatures(state.get("tool_signatures") or [], turn)
    update["tool_signatures"] = signatures
    # 记下这一轮真正写进库的 plan_id：验收按 id 查，而不是拿"最近一份"猜（2026-12-09）
    plan_id = saved_plan_id(latest_tool_batch(state["messages"]))
    if plan_id:
        update["last_saved_plan_id"] = plan_id
    steps = state.get("task_steps") or []
    if steps:
        update["task_steps"] = advance_steps(steps, successful_tool_names(turn))
        runtime.stream_writer(
            {"type": "task", "task": state.get("task_spec"), "steps": update["task_steps"]}
        )

    # 预算闸放到"推事件"之后：否则最后一轮出的题已经落库、模型也拿到了结果，
    # 却因为先去 fallback 而永远没有卡片（reviewer #16）

    if len(cited) > len(before):
        runtime.stream_writer({"type": "sources", "items": cited})   # 引用先于正文到达

    # ⭐ 出题卡片也必须在**预算闸之前**推（2026-12-09 修）：
    # 题目已经落库、ToolMessage 也已经成功返回，只因为这一轮恰好撞上预算/管控闸就不推卡片，
    # 用户会"题在库里、界面上啥也没有"。之前只把 sources 挪到了闸前，quiz 漏在闸后（注释写了、代码没做）。
    for msg in latest_tool_batch(state["messages"]):
        if not isinstance(msg, ToolMessage) or msg.name != "create_questions":
            continue
        if not isinstance(msg.content, str):
            continue
        try:
            body = json.loads(msg.content)
        except json.JSONDecodeError:
            continue
        items = body.get("items") or []
        if body.get("status") == "ok" and items and not state.get("quiz_pushed"):
            runtime.stream_writer({"type": "quiz", "items": items})
            update["quiz_pushed"] = True

    if state["remaining_steps"] <= 2:
        return Command(update=update, goto="fallback")
    if rounds >= MAX_TOOL_ROUNDS:
        return Command(update=update, goto="fallback")
    reasons = supervisor_reasons({**state, "tool_signatures": signatures})
    if reasons:
        update["supervisor_failures"] = reasons
        return Command(update=update, goto="fallback")

    return Command(update=update, goto="chat_model")