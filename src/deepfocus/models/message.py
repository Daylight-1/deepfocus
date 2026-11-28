from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class Message(Base):
    """对话里的一条消息。"""

    __tablename__ = "df_message"
    __table_args__ = (
        Index("ix_df_message_conversation_created", "conversation_id", "id"),
        {"comment": "消息：用户提问与 AI 回复，按 id 递增即时间顺序"},
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    conversation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("df_conversation.id", ondelete="CASCADE"), comment="所属对话；对话删除时级联删除"
    )
    role: Mapped[str] = mapped_column(String(10), comment="角色：user（用户）/ assistant（AI）")
    kind: Mapped[str] = mapped_column(String(10), default="chat",comment="类型：chat（聊天）/ tool（工具）")

    # 卡片/讲解等结构化附加信息（2026-11-28）：{{"quiz": [...], "explain": "..."}}
    meta: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default='{}', comment='前端附加数据：出题卡片等'
    )
    interrupted: Mapped[bool] = mapped_column(default=False, comment="是否中断")
    content: Mapped[str] = mapped_column(Text, comment="消息正文")
    sources: Mapped[list[dict] | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="本轮回答引用的 chunk 明细（chunk_id/source_name/heading/score/content）；null = 无召回或用户消息",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
