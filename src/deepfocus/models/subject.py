from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class Subject(Base):
    """空间内的科目（2026-11-26）。

    为什么单独一张表，而不是继续当自由文本：
      - 打卡、计划、统计都按 `subject` 聚合；自由文本会出现「LangGraph / langgraph / LangGraph 中断」
        三个名字各算一份，统计直接失真；
      - 空间是记忆边界，科目是该空间内部的分类，需要能新建/重命名/删除；
      - 今天页之前直接拿**空间名**当科目写库，这在"空间=工作区"之后是错的。

    约束：同一空间内科目名唯一；删空间级联删科目（ForeignKey ondelete=CASCADE）。
    """

    __tablename__ = "df_subject"
    __table_args__ = (
        UniqueConstraint("user_id", "space_id", "name", name="uq_df_subject_user_space_name"),
        Index("ix_df_subject_user_space", "user_id", "space_id"),
        {"comment": "空间内的科目：打卡/计划/统计按它聚合"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户")
    space_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("df_space.id", ondelete="CASCADE", name="fk_df_subject_space_id_df_space"),
        comment="所属学习空间（删空间时级联删科目）",
    )
    name: Mapped[str] = mapped_column(String(30), comment="科目名，如 LangGraph / MySQL / 复盘")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )