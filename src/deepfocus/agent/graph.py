from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from deepfocus.agent.context import AgentContext
from deepfocus.agent.middleware import make_fault_wrapper
from deepfocus.agent.node_policies import LLM_RETRY
from deepfocus.agent.nodes import (
    accept,
    after_tools,
    chat_model,
    dispatch,
    fallback,
    planner,
    reviewer,
    write_answer,
)
from deepfocus.agent.state import ChatState
from deepfocus.agent.tools import ALL_TOOLS


def build_graph(checkpoint, tools=None):
    """装配整张图；tools 为空时用本地 ALL_TOOLS（向后兼容测试/旧调用）。

        START → dispatch → planner → chat_model ─┬→ tools → after_tools ─┬→ chat_model
                                                 │                        └→ fallback → END
                                                 └→ write_answer → reviewer ─┬→ accept ─┬→ END
                                                                             │          ├→ chat_model（修 1 次）
                                                                             │          └→ fallback
                                                                             └→ chat_model（打回重写，最多 1 次）

    2026-11-27：砍掉两个死节点（`plan_model` / `approval`）；新增 `write_answer`（真流式）。

    2026-12-08 多智能体最小版：加 `planner`（开干前排顺序）与 `reviewer`（写完审一遍）。
      这两个节点**始终注册**，`AGENT_MULTI_AGENT_ENABLED=false` 时它们只做一次 flag 判断就放行 ——
      所以「形状恒定（8 节点 / 2 条静态边）+ flag 关时行为等同单 Agent + 没有不可达节点」同时成立。
      不按 flag 条件建图：那会造出两张形状不同的图，加模式必继续分叉（§5.1 明令禁止）。

    工具层不需要"同请求串行"的锁：`ToolBox` 每次调用自开 session，
    ToolNode 并发调多个工具时各用各的连接（以前共用 AsyncSession 会报
    concurrent operations are not permitted）。
    """
    builder = StateGraph(ChatState, context_schema=AgentContext)   # ⚠️ 漏了它 context 被静默丢弃
    builder.add_node("dispatch", dispatch)
    # 多智能体最小版（2026-12-08）：planner / reviewer **始终注册**，flag 只决定它们是否空转。
    # 不按 flag 条件建图 —— 那会造出两张形状不同的图（AGENT.md §5.1 明令禁止）。
    builder.add_node("planner", planner)
    builder.add_node("chat_model", chat_model, retry_policy=LLM_RETRY)
    builder.add_node("write_answer", write_answer)
    builder.add_node("reviewer", reviewer)
    builder.add_node("accept", accept)
    builder.add_node("tools", ToolNode(tools or ALL_TOOLS, awrap_tool_call=make_fault_wrapper()))
    builder.add_node("after_tools", after_tools)
    builder.add_node("fallback", fallback)

    # —— 全图只允许这两条静态边，其余都是 Command ——
    builder.add_edge(START, "dispatch")
    builder.add_edge("tools", "after_tools")
    return builder.compile(checkpointer=checkpoint)