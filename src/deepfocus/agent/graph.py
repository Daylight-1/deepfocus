from langgraph.graph import END, START, StateGraph

from deepfocus.agent.nodes import call_model
from deepfocus.agent.state import ChatState


def build_graph(checkpoint):
    built=StateGraph(state_schema=ChatState)
    built.add_node("call_model",call_model)
    built.add_edge(START,"call_model")
    built.add_edge("call_model",END)
    graph=built.compile(checkpointer=checkpoint)
    return graph

