from pydantic import BaseModel, ConfigDict
from datetime import datetime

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

