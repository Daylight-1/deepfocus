"""planner 节点（2026-12-08）：开干之前先排顺序。

放在 `dispatch` 之后、`chat_model` 之前。三件事都不做时**立刻放行**（flag 关 / 讲评轮 / 简单问答），
所以单 Agent 路径的行为一点没变 —— flag 关时它只是一个"多一次函数调用"的空转节点。

为什么 planner 挂了不能阻塞：规划是加分项。它失败就返回 `goto="chat_model"`，
让执行者按原来的方式干（模型没有计划也能答，只是顺序可能差一点）。
"""

from __future__ import annotations

import logging
from typing import Literal

from langchain_core.messages import HumanMessage
from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent import llm as llm_module
from deepfocus.agent.context import AgentContext
from deepfocus.agent.multi_agent import build_plan, enabled
from deepfocus.agent.nodes.common import emit_thought
from deepfocus.agent.prompts import PLANNER_SYSTEM
from deepfocus.agent.skills import effective_tools
from deepfocus.agent.state import ChatState
from deepfocus.agent.task_init import is_complex_task

logger = logging.getLogger(__name__)


def _last_user_text(state: ChatState) -> str:
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage):
            content = message.content
            return content if isinstance(content, str) else str(content)
    return ""


async def planner(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["chat_model"]]:
    if not enabled():
        return Command(goto="chat_model")
    if state.get("quiz_feedback"):
        return Command(goto="chat_model")

    text = _last_user_text(state)
    if not is_complex_task(text):
        # 一句"你好"也要先排三步，只会多一次模型调用、多一次延迟
        return Command(goto="chat_model")

    ctx = runtime.context
    model = ctx.llm or llm_module.get_chat_model()
    tool_names = [t.name for t in effective_tools(ctx, state)]
    draft = await build_plan(model, system=PLANNER_SYSTEM, user_text=text, tool_names=tool_names)
    if draft is None:
        return Command(goto="chat_model")

    steps = [{"todo": s.todo, "tools": list(s.tools)} for s in draft.steps]
    logger.info("planner: %d 步 -> %s", len(steps), "；".join(s["todo"] for s in steps)[:120])
    emit_thought(
        runtime,
        f"planner：拆成 {len(steps)} 步 —— " + "；".join(s["todo"] for s in steps),
        0,
    )
    return Command(
        update={"plan_goal": draft.goal or draft.stop_when, "plan_steps": steps},
        goto="chat_model",
    )