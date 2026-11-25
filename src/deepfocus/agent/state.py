from langgraph.graph.message import MessagesState
from langgraph.managed import RemainingSteps


class ChatState(MessagesState):
    # —— 调用方每轮传入 ——
    mode: str              # "chat" | "plan"
    retrieved: list[dict]  # 只有 RAG_PREPASS=1 的旧路径会填
    # —— 本轮计数：dispatch 清零，after_tools 累加 ——
    tool_rounds: int
    cited_chunks: list[dict]
    revision_round: int
    # —— 框架托管（只读）：防撞 recursion_limit ——
    remaining_steps: RemainingSteps