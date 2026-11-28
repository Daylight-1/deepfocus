from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class StudyRecord(Base):
    """打卡记录：一次专注结束（或手动补记）后的学习记录。"""

    __tablename__ = "df_study_record"
    __table_args__ = (
        Index("ix_df_study_record_user_id_date", "user_id", "date"),
        Index("ix_df_study_record_user_space", "user_id", "space_id"),
        {"comment": "打卡记录：用于时长统计、连续天数与热力图"},
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户")
    space_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("df_space.id", ondelete="CASCADE"),
        comment="所属学习空间（记忆边界：统计、计划都按空间隔离）"
    )
    # 2026-11-28：科目成为主组织维度（侧栏按科目分文件夹）。NULL = 未分类。
    subject_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("df_subject.id", ondelete="SET NULL"),
        nullable=True,
        comment="所属科目（NULL = 未分类）；科目删除时置空而不是级联删内容",
    )
    date: Mapped[date] = mapped_column(Date, comment="打卡日期（只有年月日，不带时区）")
    subject: Mapped[str] = mapped_column(String(50), comment="学习主题（空间内的自由标签，如 LangGraph）")
    duration_minutes: Mapped[int] = mapped_column(Integer, comment="本次时长（分钟），1~1440")
    mood: Mapped[str | None] = mapped_column(String(10), comment="心情（可空）：great / good / normal / tired")
    note: Mapped[str | None] = mapped_column(Text, comment="备注（可空），≤200 字")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
