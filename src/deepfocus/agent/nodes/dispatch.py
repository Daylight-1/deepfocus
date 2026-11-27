"""入口节点：校验上下文 + 清零本轮计数。不做任何业务判断。"""

from typing import Literal

from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent.context import AgentContext
from deepfocus.agent.state import ChatState


def dispatch(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["chat_model"]]:
    """校验 context 注入、清零本轮计数，然后去调模型。

    为什么清零必须放在一个地方：`state["messages"]` 跨轮累积（checkpoint 一直活着），
    但 `tool_rounds` / `cited_chunks` 是"本轮"的语义 —— 上一轮的 `[3]` 不能和这一轮的 `[3]`
    指向不同资料（引用编号也要复位）。

    2026-11-27 简化：原来按 `state.mode` 分流到 chat_model / plan_model，
    但 mode 在全仓只有一处写死 "chat"，plan 分支从未执行过 → 分支和节点一起删掉
    （"计划"是模型调 save_plan 工具 + 确认卡，不是一种模式）。
    """
    ctx = runtime.context
    if ctx is None or ctx.toolbox is None:
        raise RuntimeError("AgentContext.toolbox 未注入：调用方漏传 context=")
    reset_cites = getattr(ctx.toolbox, "reset_cites", None)
    if callable(reset_cites):
        reset_cites()
    return Command(update={"tool_rounds": 0, "cited_chunks": []}, goto="chat_model")