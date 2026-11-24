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
