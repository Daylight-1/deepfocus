"""题库接口的契约模型（2026-11-28）。

⭐ 分层规则（docs/ARCH.md §2）：**路由文件里不许再写 Pydantic class**，
所有请求/响应模型都在 `schemas/` 下，路由只 import。
"""

from pydantic import BaseModel, ConfigDict, Field


class GenerateIn(BaseModel):
    """出题入参。"""

    subject_id: int | None = Field(default=None, description="按科目出题；不传=整个空间")
    count: int = Field(default=5, ge=1, le=10, description="出几道（1~10）")
    topic: str = Field(default="", max_length=60, description="出题范围关键词（可空）")


class AnswerIn(BaseModel):
    """作答道。"""

    choice: int = Field(ge=0, le=3, description="你选的选项下标（0~3）")


class QuestionOut(BaseModel):
    """题库里的一道题（含答案，供题库页翻看）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    subject_id: int | None = None
    stem: str
    options: list[str]
    answer_index: int
    explanation: str = ""
    source_heading: str = ""


class AnswerOut(BaseModel):
    """判分结果。"""

    correct: bool
    answer_index: int
    explanation: str
    mastery: int | None = None
