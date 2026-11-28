from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.core.contracts import (
    DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS,
    DOCUMENT_CHUNK_HEADING_MAX_LENGTH,
)
from deepfocus.models.base import Base


class DocumentChunk(Base):
    """知识库文档 chunk：RAG 语料。"""

    __tablename__ = "df_document_chunk"
    __table_args__ = (
        Index("ix_df_document_chunk_user_source", "user_id", "source_name"),
        # ⭐ 检索按 (user_id, space_id) 过滤：空间是记忆边界，跨空间不许召回
        Index("ix_df_document_chunk_user_space", "user_id", "space_id"),
        # 分块没有 document_id：靠 (user_id, space_id, source_name) 关联文档，
        # 删文档时自动清掉它的分块（2026-11-29）
        ForeignKeyConstraint(
            ["user_id", "space_id", "source_name"],
            [
                "df_document.user_id",
                "df_document.space_id",
                "df_document.source_name",
            ],
            ondelete="CASCADE",
            name="fk_df_document_chunk_document",
        ),
        {"comment": "知识库 chunk：一条记录 = 一篇文档切出的一段文本及其向量，RAG 检索与召回率评估的语料"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户（资料按用户隔离）")
    space_id: Mapped[int] = mapped_column(
        BigInteger, comment="所属学习空间（冗余自文档：检索直接过滤，不用 join）"
    )
    source_name: Mapped[str] = mapped_column(String(255), comment="来源文档名，如 12.子图.md")
    chunk_index: Mapped[int] = mapped_column(Integer, comment="该 chunk 在原文档中的序号（从 1 开始）")
    content: Mapped[str] = mapped_column(Text, comment="chunk 文本（切分后的一段，几百字）")
    heading: Mapped[str | None] = mapped_column(
        String(DOCUMENT_CHUNK_HEADING_MAX_LENGTH), comment="chunk 标题（可空）"
    )
    embedding: Mapped[list[float]] = mapped_column(
        Vector(DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS),
        comment=f"text-embedding-v3 生成的 {DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS} 维向量",
    )
    token_count: Mapped[int | None] = mapped_column(
        Integer, comment="本段 token 数（可空：切分工具可能未返回）"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
