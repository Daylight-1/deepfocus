"""简答/计算题的阅卷结构化输出（内部契约，不是 HTTP schema）。"""

from pydantic import BaseModel, Field


class PointVerdict(BaseModel):
    point: str = Field(max_length=200, description="采分点原文")
    met: bool = Field(description="学生答案是否答到这一点")
    evidence: str = Field(default="", max_length=300, description="学生答案里的对应原话/依据")


class RubricVerdict(BaseModel):
    score: int = Field(ge=0, description="按采分点汇总的得分")
    max_score: int = Field(ge=1, description="本题满分")
    points: list[PointVerdict] = Field(default_factory=list, description="逐点判定")
    feedback: str = Field(default="", max_length=1000, description="阅卷反馈：缺什么、怎么补")