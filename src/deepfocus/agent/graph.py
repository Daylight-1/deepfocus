from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from deepfocus.agent.context import AgentContext
from deepfocus.agent.nodes import after_tools, chat_model, dispatch, fallback
from deepfocus.agent.state import ChatState
from deepfocus.agent.tools import ALL_TOOLS


def build_graph(checkpoint):
    """装配整张图：5 个节点、2 条静态边，其余全走 Command。

    2026-11-27 砍掉两个死节点（`plan_model` / `approval`）：
      - `plan_model`：`state.mode` 全仓只有一处写死 "chat"，这条分支从未执行；
      - `approval`  ：确认落在工具层（`save_plan` / `delete_plan` 各自 interrupt），
                      节点没有任何入边，等于图上的一块装饰。
    删掉后图 = 真实能跑到的路径，读图的人不会再被误导（面试也会问这个）。

    工具层不再需要"同请求串行"的锁：`ToolBox` 改成每方法自开 session，
    ToolNode 并发调多个工具时各用各的连接（以前共用一个 AsyncSession 会报
    concurrent operations are not permitted）。
    """
    builder = StateGraph(ChatState, context_schema=AgentContext)   # ⚠️ 漏了它 context 被静默丢弃
    builder.add_node("dispatch", dispatch)
    builder.add_node("chat_model", chat_model)
    builder.add_node("tools", ToolNode(ALL_TOOLS))
    builder.add_node("after_tools", after_tools)
    builder.add_node("fallback", fallback)

    # —— 全图只允许这两条静态边，其余都是 Command ——
    builder.add_edge(START, "dispatch")
    builder.add_edge("tools", "after_tools")
    return builder.compile(checkpointer=checkpoint)