from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class Conversation(Base):
    """空间下的一次对话。"""

    __tablename__ = "df_conversation"
    __table_args__ = (
        Index("ix_df_conversation_space_created", "space_id", "created_at"),
        Index("uq_df_conversation_thread_id", "thread_id", unique=True),
        {"comment": "对话：属于某个学习空间，一个空间可开多个对话"},
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    # checkpoint 的 thread_id 与自增 id 解耦：id 可能被序列回退复用，UUID 不会
    thread_id: Mapped[str] = mapped_column(
        String(64), comment="checkpoint thread id（UUID hex，不和自增 id 绑定）"
    )
    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("df_space.id", ondelete="CASCADE"), comment="所属空间；空间删除时级联删除"
    )
    # 2026-11-28：科目成为主组织维度（侧栏按科目分文件夹）。NULL = 未分类。
    subject_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("df_subject.id", ondelete="SET NULL"),
        nullable=True,
        comment="所属科目（NULL = 未分类）；科目删除时置空而不是级联删内容",
    )
    title: Mapped[str] = mapped_column(String(30), comment="对话标题，取首条消息前 14 字")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
