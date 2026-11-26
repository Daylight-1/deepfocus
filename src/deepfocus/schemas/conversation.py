from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ConversationOut(BaseModel):
    id:int
    title:str
    created_at:datetime
    model_config = ConfigDict(from_attributes=True)

class ConversationCreate(BaseModel):
    title:str|None = Field(default=None, max_length=30)

class MessageOut(BaseModel):
    id:int
    role:Literal["user","assistant"]
    kind: str = "chat"
    interrupted: bool = False
    content:str
    sources: list[dict] | None = None
    created_at:datetime
    model_config = ConfigDict(from_attributes=True)

class MessageCreate(BaseModel):
    content:str = Field(min_length=1, max_length=2000)

class ResumeIn(BaseModel):
    """确认卡上的操作（2026-11-26）。

    approve = 就按这版存；reject = 不要这版，`message` 是给模型的理由（会回灌，它据此重排）。
    """

    decision: Literal["approve", "reject"]
    message: str | None = Field(default=None, max_length=200)
