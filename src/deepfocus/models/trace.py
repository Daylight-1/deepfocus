from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class Trace(Base):
    """评估日志：RAG 召回与工具调用的明细，第一阶段只写不读。"""

    __tablename__ = "df_trace"
    __table_args__ = (
        Index('ix_df_trace_user_id_created_at', 'user_id', 'created_at'),
        Index(
            'ix_df_trace_user_conversation_created',
            'user_id',
            'conversation_id',
            'created_at',
        ),
        {"comment": "评估日志：为 RAG 召回率 / Agent 工具调用准确率留的数据口子"},
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户")
    conversation_id: Mapped[int | None] = mapped_column(
        BigInteger, comment="关联对话；评测/排障用，旧记录为空"
    )
    kind: Mapped[str] = mapped_column(String(20), comment="类型：rag（检索）/ tool（工具调用）/ chat（整轮对话）")
    query: Mapped[str | None] = mapped_column(Text, comment="检索词或用户输入（可空）")
    payload: Mapped[dict] = mapped_column(
        JSONB, comment="结构化明细：召回 chunk 与分数 / 工具名、参数、返回 / token 数"
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, comment="本段耗时（毫秒，可空）")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
