from datetime import datetime

from sqlalchemy import BigInteger, DateTime, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class Space(Base):
    """学习空间：一个空间 = 一个学习主题，里面可以开多个对话。"""

    __tablename__ = "df_space"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        {"comment": "学习空间：用户自建的学习主题，如 LangGraph / MySQL"},
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger,comment="所属用户（租户隔离键，来自 JWT 的 sub）")
    name: Mapped[str] = mapped_column(String(12), comment="空间名，1~12 字；同一用户下唯一")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
