from datetime import datetime

from pydantic import BaseModel, ConfigDict


class DocumentOut(BaseModel):
    id: int
    source_name: str
    chunk_count: int
    token_count: int
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)

class DocumentSummaryOut(BaseModel):
    documents:int
    chunks: int
    tokens: int

class DocumentListOut(BaseModel):
    documents: list[DocumentOut]
    summary: DocumentSummaryOut

class DocumentDetailsOut(BaseModel):
    id:int
    source_name:str
    origin_filename:str|None
    chunk_count:int
    token_count:int
    status:str
    updated_at:datetime
    raw_text:str|None
