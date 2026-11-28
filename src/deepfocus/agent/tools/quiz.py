"""题库工具（给模型看的合同，实现见 `services/agent/toolbox/quiz.py`）。"""

from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from pydantic import Field

from deepfocus.agent.context import AgentContext


@tool
async def create_questions(
    count: Annotated[
        int,
        Field(ge=1, le=10, description="出几道题。用户说几道就填几道；没说数量默认 5"),
    ] = 5,
    topic: Annotated[
        str,
        Field(
            default="",
            max_length=60,
            description=(
                "出题范围的关键词。用户没明说时，从**当前对话在聊的知识点**里提取；"
                "确实没有就留空（留空=不限范围）"
            ),
        ),
    ] = "",
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """从用户自己的笔记出单选题，题目会进题库并在聊天里弹出作答卡片。

    什么时候用：用户说"考考我 / 出几道题 / 给我出道题 / 测一下我"。
    什么时候别用：用户只是问概念、要总结、要计划——那些不是出题。
    ⚠️ 出完**不要**在正文里复述题干和选项：卡片会显示，正文只说明"出了几道、考什么范围"。
    ⚠️ 用户答错/答对后系统会再叫你一次，那时要**先讲清楚为什么**，再按同一知识点出一道新题。
    """
    return await runtime.context.toolbox.create_questions(count, topic)