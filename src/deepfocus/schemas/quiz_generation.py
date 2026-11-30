"""AI 出题的结构化输出契约（不直接暴露给 HTTP）。

为什么放 `schemas/` 而不是 service：
    项目规则（DECISIONS 2026-11-26）：**Pydantic 模型一律放 `schemas/`**，
    service / 路由只 import，不定义 `BaseModel`。这些模型是给
    `with_structured_output(...)` 用的内部契约，但仍然是 Pydantic 模型。

以后多题型在这里扩：
    SingleItem / MultipleItem / TrueFalseItem / FillItem ...
"""

import re

from pydantic import BaseModel, Field, model_validator

MAX_QUESTIONS = 10


class QuizItem(BaseModel):
    """单选题；字段固定，前端不用解析自由文本。"""

    stem: str = Field(max_length=400, description="题干，一句话问清")
    options: list[str] = Field(min_length=4, max_length=4, description="4 个选项，长度接近")
    answer_index: int = Field(ge=0, le=3, description="正确选项下标（0~3）")
    explanation: str = Field(default="", max_length=300, description="为什么选它，一到两句")
    source: int = Field(default=0, ge=0, description="出自第几段材料（从 0 开始）")
    # 2026-11-30：知识点标签（1~3 个），用于题库筛选/按知识点复习
    tags: list[str] = Field(default_factory=list, max_length=3, description="知识点标签，1~3 个")


class QuizDraft(BaseModel):
    questions: list[QuizItem] = Field(min_length=1, max_length=MAX_QUESTIONS)


class MultipleItem(BaseModel):
    """多选题：4~6 个选项，至少 2 个正确，且不能全部正确。"""

    stem: str = Field(max_length=400, description="题干，一句话问清")
    options: list[str] = Field(min_length=4, max_length=6, description="4~6 个选项")
    answer_indices: list[int] = Field(
        min_length=2, max_length=5, description="正确选项下标列表（0 开始，至少 2 个）"
    )
    explanation: str = Field(default="", max_length=300, description="为什么选它们")
    source: int = Field(default=0, ge=0, description="出自第几段材料（从 0 开始）")
    tags: list[str] = Field(default_factory=list, max_length=3, description="知识点标签")

    @model_validator(mode="after")
    def _check_indices(self) -> "MultipleItem":
        idx = self.answer_indices
        if len(set(idx)) != len(idx):
            raise ValueError("answer_indices 不能重复")
        if any(i < 0 or i >= len(self.options) for i in idx):
            raise ValueError("answer_indices 越界")
        if len(idx) >= len(self.options):
            raise ValueError("多选题不能所有选项都正确")
        return self


class MultipleDraft(BaseModel):
    questions: list[MultipleItem] = Field(min_length=1, max_length=MAX_QUESTIONS)


class TrueFalseItem(BaseModel):
    """判断题：只给一个陈述，答案是 true / false。"""

    stem: str = Field(max_length=400, description="一个可判断真假的陈述")
    answer: bool = Field(description="true=正确，false=错误")
    explanation: str = Field(default="", max_length=300, description="为什么")
    source: int = Field(default=0, ge=0, description="出自第几段材料（从 0 开始）")
    tags: list[str] = Field(default_factory=list, max_length=3, description="知识点标签")


class TrueFalseDraft(BaseModel):
    questions: list[TrueFalseItem] = Field(min_length=1, max_length=MAX_QUESTIONS)


class FillItem(BaseModel):
    """填空题：题干里用 `___` 标空，`blanks` 每个空给可接受写法。

    高数/物理场景要特别注意：
      - 答案用普通文本，不要 LaTeX（`x^2` 而不是 `$x^2$`）；
      - 带单位的答案把单位写进去（如 `9.8 m/s^2`）；
      - 同一个空给同义/等价写法（如 `["B+树", "B+ 树"]`、`["0.5", "1/2"]`）。
    """

    stem: str = Field(max_length=400, description="题干，用 ___ 标出每个空")
    blanks: list[list[str]] = Field(
        min_length=1, max_length=4,
        description="每个空的可接受写法列表，如 [['B+树','B+ 树'], ['9.8 m/s^2']]",
    )
    explanation: str = Field(default="", max_length=300, description="为什么")
    source: int = Field(default=0, ge=0, description="出自第几段材料（从 0 开始）")
    tags: list[str] = Field(default_factory=list, max_length=3, description="知识点标签")

    @model_validator(mode="after")
    def _check_blanks(self) -> "FillItem":
        holes = len(re.findall(r"_{2,}", self.stem))
        if holes != len(self.blanks):
            raise ValueError(f"题干有 {holes} 个空，blanks 给了 {len(self.blanks)} 个")
        cleaned = []
        for group in self.blanks:
            variants = [str(v).strip() for v in group if str(v).strip()]
            if not variants:
                raise ValueError("每个空至少给 1 个可接受写法")
            cleaned.append(variants[:4])
        self.blanks = cleaned
        return self


class FillDraft(BaseModel):
    questions: list[FillItem] = Field(min_length=1, max_length=MAX_QUESTIONS)


class RubricPoint(BaseModel):
    """简答题的一个采分点：答到给分，没答到不给。"""

    point: str = Field(max_length=200, description="采分点，一句话说清")
    score: int = Field(ge=1, le=3, description="这个采分点几分（1~3）")


class ShortItem(BaseModel):
    """简答题：不要求逐字一致，按 rubric 采分点给部分分。"""

    stem: str = Field(max_length=600, description="题干，问清要答什么")
    reference_answer: str = Field(max_length=1000, description="参考答案（不是唯一写法）")
    rubric: list[RubricPoint] = Field(
        min_length=1, max_length=4, description="采分点 1~4 个，总分 5~10"
    )
    explanation: str = Field(default="", max_length=300, description="易错点/补充")
    source: int = Field(default=0, ge=0, description="出自第几段材料（从 0 开始）")
    tags: list[str] = Field(default_factory=list, max_length=3, description="知识点标签")

    @model_validator(mode="after")
    def _check_rubric(self) -> "ShortItem":
        total = sum(p.score for p in self.rubric)
        if total > 10:
            raise ValueError(f"rubric 总分不能超过 10（当前 {total}）")
        points = [p.point.strip() for p in self.rubric]
        if any(not p for p in points):
            raise ValueError("采分点不能为空")
        if len(set(points)) != len(points):
            raise ValueError("采分点不能重复")
        return self


class ShortDraft(BaseModel):
    questions: list[ShortItem] = Field(min_length=1, max_length=MAX_QUESTIONS)


class CalcItem(ShortItem):
    """计算题：简答的 rubric + 一个可由 SymPy 校验的最终答案。"""

    final_answer: str = Field(
        max_length=200,
        description="最终答案，只写数值/表达式（不带单位；乘法 *，幂 **）",
    )

    @model_validator(mode="after")
    def _check_final(self) -> "CalcItem":
        if not (self.final_answer or "").strip():
            raise ValueError("计算题 final_answer 不能为空")
        return self


class CalcDraft(BaseModel):
    questions: list[CalcItem] = Field(min_length=1, max_length=MAX_QUESTIONS)