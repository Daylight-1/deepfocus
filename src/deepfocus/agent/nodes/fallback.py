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
    """超预算 / 验收失败收场：固定话术 + 结束。

    让模型在"查太多轮"或"验收不通过"时硬答，它会开始编 —— 所以这句话写死在代码里，
    而且要能独立成话（用户只看到这一句，没有上下文）。
    """
    failures = [str(x) for x in (state.get("accept_failures") or []) if str(x).strip()]
    supervisor = [str(x) for x in (state.get("supervisor_failures") or []) if str(x).strip()]
    if supervisor:
        text = (
            "任务被运行管控中止，我没有继续烧资源。\n"
            + "\n".join(f"- {reason}" for reason in supervisor[:5])
        )
    elif failures:
        text = (
            "任务没有通过验收，我没有把它标成完成。\n"
            + "\n".join(f"- {reason}" for reason in failures[:5])
        )
    else:
        text = FALLBACK_TEXT

    # ⚠️ 2026-12-09：必须**主动推给前端**。
    # 之前只往 messages 里追加一条 AIMessage，而 `_stream_graph` 的 updates 分支只在
    # "这一轮还没推过正文"时才把 AI 消息当正文推；一旦已经流式写过回答（accept 连续失败、
    # 工具回环后超预算），这句兜底话就既不显示也不落库 —— 用户只看到任务卡红了。
    writer = getattr(runtime, "stream_writer", None)
    if callable(writer):
        writer({"type": "fallback_text", "text": text})
    return Command(update={"messages": [AIMessage(content=text)]}, goto=END)