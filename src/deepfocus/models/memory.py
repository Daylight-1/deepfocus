from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.core.contracts import DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS
from deepfocus.models.base import Base


class Memory(Base):
    """Agent 记忆：从对话里**提炼**出来的事实/偏好/决策。

    和别的表的关系（别混）：
      - `df_message` / checkpoint = 会话原文（不提炼，照原样存）
      - `df_document_chunk`   = 空间里的资料原文（RAG 检索）
      - **本表**              = 提炼后的一句话结论（跨会话复用）

    三层作用域（scope）：
      - `global`  ：跨空间可见（用户偏好、长期目标）
      - `space`   ：只在 space_id 内可见（这个空间的科目/进度/决策）—— 记忆不同步的落点
      - `session` ：只在 conversation_id 内可见（本轮结论、待办）
    检索时必须**先按 scope/space 过滤再算相似度**，不能先全库搜再过滤。
    """

    __tablename__ = "df_memory"
    __table_args__ = (
        Index("ix_df_memory_scope", "user_id", "scope", "space_id"),
        Index("ix_df_memory_space", "user_id", "space_id"),
        Index("ix_df_memory_session", "user_id", "conversation_id"),
        {"comment": "Agent 记忆：提炼后的事实/偏好/决策，按 global/space/session 三层隔离"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户")
    scope: Mapped[str] = mapped_column(
        String(10), comment="global / space / session（作用域）"
    )
    space_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("df_space.id", ondelete="CASCADE"),
        comment="scope=space 时必填；global/session 为空"
    )
    conversation_id: Mapped[int | None] = mapped_column(
        BigInteger, comment="scope=session 时必填"
    )
    kind: Mapped[str] = mapped_column(
        String(16), comment="fact / preference / decision / episode"
    )
    content: Mapped[str] = mapped_column(
        Text, comment="一句话结论（不是原文，原文在 df_message）"
    )
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS), comment="语义检索用（可空，先落库后补）"
    )
    source_refs: Mapped[list] = mapped_column(
        JSONB, server_default="[]", comment="来源：message_id / tool_trace_id / document_id 列表"
    )
    confidence: Mapped[float] = mapped_column(
        Float, server_default="0.8", comment="置信度 0~1"
    )
    importance: Mapped[int] = mapped_column(
        Integer, server_default="3", comment="1~5，注入排序用"
    )
    status: Mapped[str] = mapped_column(
        String(12),
        server_default="active",
        comment="active / superseded / deleted（不做 candidate：即时生效，用户可删）",
    )
    supersedes_id: Mapped[int | None] = mapped_column(
        BigInteger, comment="被这条替代的旧记忆 id（版本链，不覆盖历史）"
    )
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="这条事实什么时候被观察到"
    )
    valid_from: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), comment="事实开始成立的时间（可空）"
    )
    valid_to: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), comment="事实失效时间（可空，空=仍有效）"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        comment="更新时间",
    )