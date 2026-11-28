from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class Document(Base):
    """知识库文档：一篇文档一行，记录状态与统计。

    df_document_chunk 存的是内容（切出来的片段 + 向量），本表是"文件柜的索引"：
    用户看到的资料库列表来自这里，chunk 表只服务检索。

    为什么不能只靠 chunk 表反推：解析失败的文档没有 chunk，在 chunk 表里等于不存在；
    而它必须能在列表里出现、并且带上失败原因。
    """

    __tablename__ = "df_document"
    __table_args__ = (
        # 同一空间内文件名唯一；不同空间允许重名（科目 A 和科目 B 都可以有 `笔记.md`）
        UniqueConstraint(
            "user_id", "space_id", "source_name", name="uq_df_document_user_space_source"
        ),
        Index("ix_df_document_user_status", "user_id", "status"),
        Index("ix_df_document_user_space", "user_id", "space_id"),
        {"comment": "知识库文档：一篇一行，记录状态与统计；分块内容在 df_document_chunk"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户")
    space_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("df_space.id", ondelete="CASCADE"),
        comment="所属学习空间（记忆边界：资料、检索、计划都按空间隔离）"
    )
    # 2026-11-28：科目成为主组织维度（侧栏按科目分文件夹）。NULL = 未分类。
    subject_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("df_subject.id", ondelete="SET NULL"),
        nullable=True,
        comment="所属科目（NULL = 未分类）；科目删除时置空而不是级联删内容",
    )
    source_name: Mapped[str] = mapped_column(
        String(255), comment="文档身份：离线灌库是相对路径，上传是文件名"
    )
    origin_filename: Mapped[str | None] = mapped_column(
        String(255), comment="用户看到的原始文件名（可空）"
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default="done",
        server_default="done",
        comment="状态：pending / processing / done / failed",
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, comment="失败原因，如扫描版 PDF 无可提取文字（可空）"
    )
    chunk_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="分块数（冗余，列表页直接读）"
    )
    token_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="token 合计（冗余）"
    )
    content_hash: Mapped[str | None] = mapped_column(
        String(64), comment="解析后文本的 sha256，将来做增量更新时读（可空）"
    )
    raw_text: Mapped[str | None] = mapped_column(
        Text,
        deferred=True,
        comment="解析后的完整 markdown 原文；改切分参数时不用重新解析 PDF（可空）",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        comment="更新时间（重灌时刷新）",
    )
