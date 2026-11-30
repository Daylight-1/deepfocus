"""题库子图（独立编译，不注册进聊天主图）。

入口：
    from deepfocus.agent.subgraphs.quiz import quiz_graph
    result = await quiz_graph.ainvoke(state, context=QuizContext(llm=...))
"""

from deepfocus.agent.subgraphs.quiz.graph import build_quiz_graph, quiz_graph
from deepfocus.agent.subgraphs.quiz.state import QuizContext, QuizGenState

__all__ = ["QuizContext", "QuizGenState", "build_quiz_graph", "quiz_graph"]