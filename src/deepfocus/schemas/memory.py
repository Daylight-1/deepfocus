from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class MemoryOut(BaseModel):
    """记忆条目（前端记忆页用）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    scope: str
    kind: str
    content: str
    importance: int
    space_id: int | None = None
    conversation_id: int | None = None
    status: str
    created_at: datetime
    observed_at: datetime


class MemoryUpdateIn(BaseModel):
    """改内容或重要度（作用域不改：改层级等于换一条记忆，要删了重记）。"""

    content: str | None = Field(default=None, min_length=1, max_length=200)
    importance: int | None = Field(default=None, ge=1, le=5)