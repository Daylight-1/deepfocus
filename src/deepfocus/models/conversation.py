from datetime import datetime
from sqlalchemy import BigInteger, String, DateTime, func, Index
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import ForeignKey

from deepfocus.models.base import Base


class Conversation(Base):
    """空间下的一次对话。"""

    __tablename__ = "df_conversation"
    __table_args__ = (
        Index("ix_df_conversation_space_created", "space_id", "created_at"),
        {"comment": "对话：属于某个学习空间，一个空间可开多个对话"},
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("df_space.id", ondelete="CASCADE"), comment="所属空间；空间删除时级联删除"
    )
    title: Mapped[str] = mapped_column(String(30), comment="对话标题，取首条消息前 14 字")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
