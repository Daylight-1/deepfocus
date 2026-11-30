"""题库工具（给模型看的合同，实现见 `services/agent/toolbox/quiz.py`）。"""

from typing import Annotated, Literal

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
    types: Annotated[
        list[Literal["single", "multiple", "true_false", "fill", "short", "calc"]],
        Field(
            max_length=6,
            description=(
                "题型列表：single 单选 / multiple 多选 / true_false 判断 / fill 填空 / short 简答 / calc 计算。"
                "用户没指定就默认 single"
            ),
        ),
    ] = ["single"],
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """从用户自己的笔记出题（单选/多选/判断），题目会进题库并在聊天里弹出作答卡片。

    什么时候用：用户说"考考我 / 出几道题 / 给我出道题 / 测一下我"。
    什么时候别用：用户只是问概念、要总结、要计划——那些不是出题。
    ⚠️ 出完**不要**在正文里复述题干和选项：卡片会显示，正文只说明"出了几道、考什么范围"。
    ⚠️ 用户答完一轮后系统会单独触发一次"讲评"，那条链路不暴露本工具，你不需要再调。
    """
    # #9：同一轮只允许出一批题。`quiz_pushed` 为真说明这轮已经出过 ——
    # 之前只拦"推卡片"，模型再调一次照样落库（白烧 token、题目只在题库里）
    if getattr(runtime, "state", None) and runtime.state.get("quiz_pushed"):
        return {
            "status": "denied",
            "error": {"code": "QUIZ_ALREADY_PUSHED", "message": "这一轮已经出过题了，不要重复出题"},
            "hint": "直接告诉用户在看卡片作答即可，不要再调用本工具。",
        }
    return await runtime.context.toolbox.create_questions(
        count, topic, types=types, memory_block=runtime.context.memory_block
    )