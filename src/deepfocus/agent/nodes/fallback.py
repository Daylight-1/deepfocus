"""兜底节点：超预算时给一句固定话术。 **这句话必须由代码说，不能让模型"硬答"。**"""

from typing import Literal

from langchain_core.messages import AIMessage
from langgraph.graph import END
from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent.context import AgentContext
from deepfocus.agent.nodes.common import FALLBACK_TEXT
from deepfocus.agent.state import ChatState


def fallback(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["__end__"]]:
    """超预算收场：固定话术 + 结束。

    让模型在"查太多轮"时硬答，它会开始编 —— 所以这句话写死在代码里，
    而且要能独立成话（用户只看到这一句，没有上下文）。
    """
    return Command(update={"messages": [AIMessage(content=FALLBACK_TEXT)]}, goto=END)