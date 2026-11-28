from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class StudyPlan(Base):
    """一周学习计划。

    只落 `approved` / `superseded` 两种状态（ADR-007 双轨制）：
    生成阶段的草案只活在会话 checkpoint 里 —— 用户连改 3 轮就写 3 行 draft 是脏数据，
    而且 checkpoint 才是执行真相。`status='draft'` 是留给以后「草稿箱」的，当前代码不会写。
    """

    __tablename__ = "df_study_plan"
    __table_args__ = (
        # ⭐ 部分唯一索引：一个用户一周最多一份**生效**计划。
        # 为什么加 `where status='approved'`：被 superseded 的旧计划必须能留在表里（历史），
        # 不加条件的话第二次 approve 会被唯一约束直接挡掉。
        Index(
            "uq_df_study_plan_user_space_week_approved",
            "user_id",
            "space_id",
            "week_start",
            unique=True,
            postgresql_where=text("status = 'approved'"),
        ),
        Index("ix_df_study_plan_user_space", "user_id", "space_id"),
        {"comment": "学习计划：同一用户同一周最多一份生效计划（部分唯一索引保证）"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户（租户隔离键，来自 JWT 的 sub）")
    space_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("df_space.id", ondelete="CASCADE"),
        comment="所属学习空间（记忆边界：计划按空间隔离）"
    )
    # 2026-11-28：科目成为主组织维度（侧栏按科目分文件夹）。NULL = 未分类。
    subject_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("df_subject.id", ondelete="SET NULL"),
        nullable=True,
        comment="所属科目（NULL = 未分类）；科目删除时置空而不是级联删内容",
    )
    week_start: Mapped[date] = mapped_column(Date, comment="计划起始周（通常是周一）")
    days: Mapped[list] = mapped_column(
        JSONB, comment="计划正文：[{date, dow, items:[{subject, minutes, reason}]}]"
    )
    note: Mapped[str] = mapped_column(
        Text, server_default="", comment="汇总说明，如「总计 8.2 小时」"
    )
    status: Mapped[str] = mapped_column(
        String(20),
        server_default="approved",
        comment="approved / superseded（draft 预留，当前不写）",
    )
    thread_id: Mapped[str | None] = mapped_column(
        String(80), comment="= str(conversation_id)，计划在哪次对话里生成"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )