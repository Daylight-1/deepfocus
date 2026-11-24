from langgraph.graph.message import MessagesState


class ChatState(MessagesState):
    retrieved: list[dict]
