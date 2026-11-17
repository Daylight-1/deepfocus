"""RAG 入库管道。

四段，按顺序串起来：

① Loader    deepfocus.services.rag.loader      读 md/pdf/docx/pptx → [{source_name, content}]
② Splitter  deepfocus.services.rag.splitter    按标题切 → [{heading, content}]
③ Embedding deepfocus.services.rag.embedding   批量转向量（DashScope embedding，1024 维）
④ Store     deepfocus.services.rag.store       按 source_name 先删后插（幂等）

编排在 pipeline.NotesIngestor；这里把常用名字抬到包级，省得记子模块路径。
"""

from deepfocus.services.rag.embedding import (
    EMBED_API_MAX_BATCH_SIZE,
    embed_texts,
    get_embed_client,
)
from deepfocus.services.rag.formats import (
    MD_SUFFIXES,
    OFFICE_SUFFIXES,
    SLIDE_SUFFIXES,
    SUPPORTED_SUFFIXES,
)
from deepfocus.services.rag.loader import get_markitdown, load_documents, parse_file
from deepfocus.services.rag.pipeline import NotesIngestor, ingest_text
from deepfocus.core.config import RagSettings, get_rag_settings
from deepfocus.services.rag.splitter import (
    HEADING_MAX_LEN,
    count_tokens,
    split_document,
)
from deepfocus.services.rag.store import (
    EMBEDDING_DIMENSIONS,
    ingest_document,
)

__all__ = [
    "EMBED_API_MAX_BATCH_SIZE",
    "EMBEDDING_DIMENSIONS",
    "HEADING_MAX_LEN",
    "MD_SUFFIXES",
    "NotesIngestor",
    "OFFICE_SUFFIXES",
    "RagSettings",
    "SLIDE_SUFFIXES",
    "SUPPORTED_SUFFIXES",
    "count_tokens",
    "embed_texts",
    "get_embed_client",
    "get_markitdown",
    "get_rag_settings",
    "ingest_document",
    "ingest_text",
    "load_documents",
    "parse_file",
    "split_document",
]
