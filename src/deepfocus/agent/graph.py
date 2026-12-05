from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from deepfocus.agent.context import AgentContext
from deepfocus.agent.middleware import make_fault_wrapper
from deepfocus.agent.node_policies import LLM_RETRY
from deepfocus.agent.nodes import after_tools, accept, chat_model, dispatch, fallback, write_answer
from deepfocus.agent.state import ChatState
from deepfocus.agent.tools import ALL_TOOLS


def build_graph(checkpoint, tools=None):
    """装配整张图；tools 为空时用本地 ALL_TOOLS（向后兼容测试/旧调用）。

        START → dispatch → chat_model ─┬→ tools → after_tools ─┬→ chat_model
                                       │                        └→ fallback → END
                                       └→ write_answer → accept ─┬→ END
                                                                  ├→ chat_model（修 1 次）
                                                                  └→ fallback

    2026-11-27 两次改动：
      - 砍掉两个死节点（`plan_model` / `approval`）：前者因 `state.mode` 恒为 "chat" 从未执行，
        后者因确认落在工具层而没有任何入边；
      - 新增 `write_answer`：收工时单独一步把要点写成正文（真流式）。
        之前它藏在 `chat_model` 函数体里，图读不出"决策完还要写一次"。

    工具层不需要"同请求串行"的锁：`ToolBox` 每次调用自开 session，
    ToolNode 并发调多个工具时各用各的连接（以前共用 AsyncSession 会报
    concurrent operations are not permitted）。
    """
    builder = StateGraph(ChatState, context_schema=AgentContext)   # ⚠️ 漏了它 context 被静默丢弃
    builder.add_node("dispatch", dispatch)
    builder.add_node("chat_model", chat_model, retry_policy=LLM_RETRY)
    builder.add_node("write_answer", write_answer)
    builder.add_node("accept", accept)
    builder.add_node("tools", ToolNode(tools or ALL_TOOLS, awrap_tool_call=make_fault_wrapper()))
    builder.add_node("after_tools", after_tools)
    builder.add_node("fallback", fallback)

    # —— 全图只允许这两条静态边，其余都是 Command ——
    builder.add_edge(START, "dispatch")
    builder.add_edge("tools", "after_tools")
    return builder.compile(checkpointer=checkpoint)