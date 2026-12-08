"""题库工具（给模型看的合同，实现见 `services/agent/toolbox/quiz.py`）。"""

from typing import Annotated, Literal

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from pydantic import Field

from deepfocus.agent.context import AgentContext


@tool
async def review_mistakes(
    subject: Annotated[
        str,
        Field(
            default="",
            max_length=30,
            description="科目名，例如「物理」。留空 = 当前对话的科目（对话没设科目时看整个空间）",
        ),
    ] = "",
    limit: Annotated[
        int,
        Field(ge=1, le=50, description="最多分析多少条错题，默认 20。错题很多时不用一次全看"),
    ] = 20,
    only_due: Annotated[
        bool,
        Field(description="true = 只看今天该复习的（间隔复习已到期）；用户问「今天该复习哪些」时用"),
    ] = False,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """把错题按**知识点**聚类，并给出重练顺序（哪一簇先练、为什么）。

    什么时候用：用户说"我老是错""错题怎么复习""哪些知识点最弱""帮我订个重练计划"，
    或者你要判断"他这块到底学没学会"。
    返回里 `order` 就是建议的重练顺序；`clusters` 每簇带题目 id 与掌握度。
    什么时候别用：用户还没做过题（会返回 empty，那时先出题）；问的是笔记内容（走 search_notes）。
    ⚠️ 不要逐题复述题干；用户要落成计划时，把重练项写进 `save_plan` 的 day.items。
    """
    return await runtime.context.toolbox.review_mistakes(subject, limit, only_due)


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