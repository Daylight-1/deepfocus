"""题库独立子图：START → plan →(Send 按题型)→ generate_type → validate → END。

⭐ 这是一张**独立编译**的图，不注册进聊天主图（`agent/graph.py`）。
由 `services.question_service.generate_questions` 调用；HTTP 和聊天工具共用。
"""

from langgraph.graph import END, START, StateGraph

from deepfocus.agent.subgraphs.quiz.nodes import fan_out, generate_type, plan, validate
from deepfocus.agent.subgraphs.quiz.state import QuizContext, QuizGenState


def build_quiz_graph(checkpoint=None):
    builder = StateGraph(QuizGenState, context_schema=QuizContext)
    builder.add_node("plan", plan)
    builder.add_node("generate_type", generate_type)
    builder.add_node("validate", validate)

    builder.add_edge(START, "plan")
    # plan 产出 tasks；fan_out 为每个题型发一个 Send（动态扇出）
    builder.add_conditional_edges(
        "plan",
        fan_out,
        {"generate_type": "generate_type", "validate": "validate"},
    )
    builder.add_edge("generate_type", "validate")
    builder.add_edge("validate", END)
    return builder.compile(checkpointer=checkpoint)


quiz_graph = build_quiz_graph()