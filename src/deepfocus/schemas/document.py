from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DocumentOut(BaseModel):
    id: int
    source_name: str
    chunk_count: int
    token_count: int
    updated_at: datetime
    subject_id: int | None = None
    model_config = ConfigDict(from_attributes=True)

class DocumentUpdate(BaseModel):
    """改正文（2026-11-28）：保存后重新切分+向量化。"""

    content: str = Field(min_length=1, max_length=200_000)


class DocumentSummaryOut(BaseModel):
    documents:int
    chunks: int
    tokens: int

class DocumentListOut(BaseModel):
    documents: list[DocumentOut]
    summary: DocumentSummaryOut

class NoteIn(BaseModel):
    """用户手写笔记：标题 + markdown 正文（正文会走切分/向量化落进资料库）。"""

    title: str = Field(min_length=1, max_length=80)
    content: str = Field(min_length=1, max_length=200_000)
    subject_id: int | None = Field(default=None, description="所属科目；不传 = 未分类")


class DocumentDetailsOut(BaseModel):
    id:int
    source_name:str
    origin_filename:str|None
    chunk_count:int
    token_count:int
    status:str
    updated_at:datetime
    raw_text:str|None
