"""题库接口的契约模型（2026-11-28）。

⭐ 分层规则（docs/ARCH.md §2）：**路由文件里不许再写 Pydantic class**，
所有请求/响应模型都在 `schemas/` 下，路由只 import。
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class GenerateIn(BaseModel):
    """出题入参。"""

    subject_id: int | None = Field(default=None, description="按科目出题；不传=整个空间")
    count: int = Field(default=5, ge=1, le=10, description="出几道（1~10）")
    topic: str = Field(default="", max_length=60, description="出题范围关键词（可空）")
    # 2026-11-30：多题型；默认仍单选。数量按题型均分。
    types: list[Literal["single", "multiple", "true_false", "fill", "short", "calc"]] = Field(
        default_factory=lambda: ["single"], max_length=6,
        description="题型列表；默认 [single]",
    )


class AnswerIn(BaseModel):
    """作答：单选 choice / 多选 choices / 判断 value / 填空 text（四选一）。"""

    choice: int | None = Field(default=None, ge=0, le=5, description="单选下标（0~5，按选项数裁）")
    choices: list[int] | None = Field(
        default=None, min_length=1, max_length=6, description="多选下标列表"
    )
    value: bool | None = Field(default=None, description="判断题答案")
    text: str | None = Field(default=None, max_length=4000, description="填空/简答/计算过程文本")
    blanks: list[str] | None = Field(
        default=None, min_length=1, max_length=4, description="填空每个空的答案（多空）"
    )
    final: str | None = Field(
        default=None, max_length=500, description="计算题的最终答案（与 text 过程一起提交）"
    )

    @model_validator(mode="after")
    def _answer_shape(self) -> "AnswerIn":
        primary = [self.choice, self.choices, self.value]
        if sum(x is not None for x in primary) > 1:
            raise ValueError("choice / choices / value 只能提供一个")
        if any(x is not None for x in primary) and (
            self.text is not None or self.blanks is not None or self.final is not None
        ):
            raise ValueError("选择题/判断题不能同时带 text / blanks / final")
        if self.blanks is not None and (self.text is not None or self.final is not None):
            raise ValueError("blanks 不能和 text / final 同时出现")
        if self.final is not None and self.text is None:
            raise ValueError("计算题 final 必须和 text（解题过程）一起提交")
        if not any(x is not None for x in primary) and self.text is None and self.blanks is None:
            raise ValueError("必须提供 choice / choices / value / text / blanks 之一")
        return self


class QuestionOut(BaseModel):
    """题库里的一道题（含答案，供题库页翻看）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    subject_id: int | None = None
    question_type: str = "single"
    stem: str
    options: list[str]
    answer_index: int | None = None
    answer: dict | None = None
    knowledge_tags: list[str] = Field(default_factory=list)
    explanation: str = ""
    source_heading: str = ""


class AnswerOut(BaseModel):
    """判分结果。"""

    attempt_id: int | None = None
    correct: bool
    answer_index: int | None = None
    question_type: str = "single"
    answer: dict | None = None
    explanation: str
    score: int | None = None
    max_score: int | None = None
    feedback: str = ""
    points: list[dict] = Field(default_factory=list)
    final_ok: bool | None = None
    mastery: int | None = None
