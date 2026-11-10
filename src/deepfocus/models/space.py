from datetime import datetime

from deepfocus.models.base import Base
from sqlalchemy import UniqueConstraint
from sqlalchemy.orm import Mapped
from sqlalchemy import func
from sqlalchemy import BigInteger, String, DateTime
from sqlalchemy.orm import mapped_column


class Space(Base):
    """学习空间：一个空间 = 一个学习主题，里面可以开多个对话。"""

    __tablename__ = "df_space"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        {"comment": "学习空间：用户自建的学习主题，如 LangGraph / MySQL"},
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger,comment="所属用户（第一阶段取 X-User-Id 请求头）")
    name: Mapped[str] = mapped_column(String(12), comment="空间名，1~12 字；同一用户下唯一")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
