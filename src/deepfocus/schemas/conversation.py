from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ConversationOut(BaseModel):
    id:int
    title:str
    created_at:datetime
    subject_id: int | None = None
    model_config = ConfigDict(from_attributes=True)

class ConversationCreate(BaseModel):
    title:str|None = Field(default=None, max_length=30)
    subject_id: int | None = Field(default=None, description="所属科目；不传 = 未分类")

class ConversationUpdate(BaseModel):
    """移动对话到别的科目（2026-11-28）。传 null = 挪到未分类。"""

    subject_id: int | None = None


class MessageOut(BaseModel):
    id:int
    role:Literal["user","assistant"]
    kind: str = "chat"
    interrupted: bool = False
    content:str
    sources: list[dict] | None = None
    # 前端附加数据：出题卡片 / 讲解（刷新后靠它恢复，2026-11-28）
    meta: dict = {}
    created_at:datetime
    model_config = ConfigDict(from_attributes=True)

class MessageCreate(BaseModel):
    content:str = Field(min_length=1, max_length=2000)
    # 本轮用哪个技能（2026-12-08）：不传 = 不加载；也可以在正文开头写 `/技能名`。
    # 技能会收窄工具白名单并把技能指令插进系统提示，见 docs/SKILL.md。
    skill: str | None = Field(default=None, max_length=64)

class ResumeIn(BaseModel):
    """确认卡上的操作（2026-11-26；2026-11-28 加 `edit`）。

    - `approve` = 就按这版存
    - `edit`    = **用户就地改了条目**，`days` 是改后的整份（工具层校验后直接落库，不再调模型）
    - `reject`  = 不要这版，`message` 是给模型的理由（会回灌，它据此重排）
    """

    decision: Literal["approve", "edit", "reject"]
    message: str | None = Field(default=None, max_length=200)
    days: list[dict] | None = Field(
        default=None,
        max_length=7,
        description="仅 decision=edit 时用：用户改后的完整条目（结构同 save_plan 的 days）",
    )


from deepfocus.schemas.question import AnswerIn


class QuizAnswer(AnswerIn):
    """一道题的作答（2026-11-30 起支持单选/多选/判断/填空）。"""

    question_id: int = Field(gt=0)
    # /questions/{id}/answer 返回的作答记录 id；讲评时按它读判分结果，避免再调一次模型
    attempt_id: int | None = Field(default=None, gt=0)


class QuizFollowupIn(BaseModel):
    """答完一轮卡片后的讲评请求：一轮 N 道题一起提交。"""

    answers: list[QuizAnswer] = Field(min_length=1, max_length=20)
