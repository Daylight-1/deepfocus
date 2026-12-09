"""reviewer 节点（2026-12-08）：写完换个视角审一遍。

放在 `write_answer` 之后、`accept` 之前。`accept` 只做**程序验收**（合同兑现没有、状态对不对），
判断不了"答非所问 / 说查了其实没查"这类质量问题 —— 这就是 reviewer 补的位。

三条边界（都很重要）：
    1. **只审一次正文**（非流式，不 bind_tools），不重写；
    2. **打回最多 `AGENT_REVIEW_MAX_ROUNDS` 次**，到上限就直接交给 accept（再由它兜底）；
    3. **reviewer 自己挂了按通过处理** —— 审查器不能成为新的故障源
       （和"摘要失败退回截断"同一条原则）。
"""

from __future__ import annotations

import logging
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent import llm as llm_module
from deepfocus.agent.context import AgentContext
from deepfocus.agent.multi_agent import (
    enabled,
    max_review_rounds,
    render_plan,
    review_draft,
    tool_summary,
)
from deepfocus.agent.nodes.common import emit_thought
from deepfocus.agent.prompts import REVIEWER_SYSTEM
from deepfocus.agent.state import ChatState
from deepfocus.agent.task import TaskSpec, render_task_spec

logger = logging.getLogger(__name__)


def _last_user_text(state: ChatState) -> str:
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage):
            content = message.content
            return content if isinstance(content, str) else str(content)
    return ""


def _last_answer(state: ChatState) -> str:
    """write_answer 刚追加的那条 assistant 正文。"""
    for message in reversed(state.get("messages") or []):
        if isinstance(message, AIMessage) and isinstance(message.content, str) and message.content.strip():
            return message.content
    return ""


def _task_block(state: ChatState) -> str:
    data = state.get("task_spec")
    if not data:
        return ""
    try:
        return render_task_spec(TaskSpec.model_validate(data))
    except Exception:  # noqa: BLE001
        return ""


async def reviewer(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["accept", "chat_model"]]:
    if not enabled():
        return Command(goto="accept")
    if state.get("quiz_feedback"):
        # 讲评轮是"照判分结果解释"，审稿在这里只会添乱
        return Command(goto="accept")

    # 多智能体开时，正文还停在草稿里（write_answer 没推、也没进 messages）。
    # 审过之后这里才把它变成"最终回答"并推给前端 —— 打回时用户一版废稿都看不到。
    draft = (state.get("answer_draft") or "").strip()
    answer = draft or _last_answer(state)
    if len(answer) < 40:
        # 一两句话的回答没有可审的余地（而且多半是"我查不到"这类急事）
        if draft:
            return _publish(runtime, draft)
        return Command(goto="accept")

    ctx = runtime.context
    model = ctx.llm or llm_module.get_chat_model()
    verdict = await review_draft(
        model,
        system=REVIEWER_SYSTEM,
        user_text=_last_user_text(state),
        answer=answer,
        task_block=_task_block(state),
        plan_block=render_plan(state.get("plan_goal") or "", state.get("plan_steps") or []),
        tool_summary=tool_summary(state.get("messages") or []),
    )
    if verdict is None or verdict.verdict != "revise" or not verdict.issues:
        logger.info(
            "reviewer: pass（%s）", "审阅器不可用，按通过处理" if verdict is None else "无问题"
        )
        if draft:
            return _publish(runtime, draft)     # 通过：草稿转正 + 推给前端
        return Command(goto="accept")

    rounds = int(state.get("review_rounds") or 0)
    logger.info("reviewer: revise rounds=%d issues=%s", rounds, "；".join(verdict.issues[:3])[:150])
    if rounds >= max_review_rounds():
        # 已修过一轮还不满意：交给 accept 收场（它要么放行，要么带着失败原因走 fallback）
        emit_thought(runtime, "reviewer：仍是同一批问题，不再打回，交给验收", rounds + 1)
        if draft:
            # 到上限就放行这一版（用户总得看到点东西），但把问题记进 state 供验收参考
            published = _publish(runtime, draft)
            return Command(update={**published.update, "review_issues": list(verdict.issues)}, goto="accept")
        return Command(update={"review_issues": list(verdict.issues)}, goto="accept")

    emit_thought(
        runtime,
        "reviewer 打回：" + "；".join(verdict.issues[:3]),
        rounds + 1,
    )
    return Command(
        update={
            "review_issues": list(verdict.issues),
            "review_hint": verdict.fix_hint,
            "review_rounds": rounds + 1,
            # 清掉旧要点与废稿：重写必须重新决策，也不能把上一版漏给用户
            "final_outline": "",
            "answer_draft": "",
        },
        goto="chat_model",
    )


def _publish(runtime: Runtime[AgentContext], text: str) -> Command:
    """把审过的草稿转成最终回答：落进 messages + 一次性推给前端。

    为什么用 custom 事件而不是直接依赖 `messages` 流：这次不是 token 流（是一次性文本），
    `_stream_graph` 的 updates 分支只在"本轮没推过正文"时才补推，作者已推过就容易漏。
    """
    writer = getattr(runtime, "stream_writer", None)
    if callable(writer):
        writer({"type": "answer_text", "text": text})
    return Command(
        update={"messages": [AIMessage(content=text)], "answer_draft": ""},
        goto="accept",
    )