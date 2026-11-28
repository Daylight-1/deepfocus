"""题库：AI 从笔记出的题（df_question）+ 答错沉淀的错题（df_mistake）。

为什么两张表而不是一张：
  - `df_question` 是"题目本身"（可以反复做、可以共享给同一科目的复习）；
  - `df_mistake` 是"我答错过它"这件事（掌握度、答错次数、上次复习时间都挂在这里）。
  合成一张会让"同一道题错两次"无处可放。

2026-11-28：题库是 **AI 出的题**（从该科目的笔记片段生成），不是手工录入为主。
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class Question(Base):
    """一道题（AI 生成）。选项与答案都存 JSON，便于以后扩题型。"""

    __tablename__ = "df_question"
    __table_args__ = (
        Index("ix_df_question_user_space_subject", "user_id", "space_id", "subject_id"),
        Index("ix_df_question_created", "user_id", "created_at"),
        {"comment": "AI 出的题：题干 + 选项 + 答案 + 解析，带出处 chunk"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户")
    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("df_space.id", ondelete="CASCADE"), comment="所属空间"
    )
    subject_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("df_subject.id", ondelete="SET NULL"),
        nullable=True,
        comment="所属科目（NULL = 未分类）",
    )
    # 单选题：options 是 4 个字符串，answer 是正确项的下标（0~3）
    stem: Mapped[str] = mapped_column(Text, comment="题干")
    options: Mapped[list] = mapped_column(JSONB, comment="选项列表，如 ['A…','B…','C…','D…']")
    answer_index: Mapped[int] = mapped_column(Integer, comment="正确选项下标（从 0 开始）")
    explanation: Mapped[str] = mapped_column(Text, default="", server_default="", comment="解析")
    difficulty: Mapped[str] = mapped_column(
        String(10), default="normal", server_default="normal", comment="easy / normal / hard"
    )
    # 出处：便于"这题出自哪篇笔记"，也让错题能跳回原文
    source_doc_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("df_document.id", ondelete="SET NULL"), nullable=True, comment="出题所用文档"
    )
    source_heading: Mapped[str] = mapped_column(
        String(200), default="", server_default="", comment="出自哪一节（原样抄 chunk 的 heading）"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )


class Mistake(Base):
    """我答错的一道题（掌握度 / 复习状态挂在这）。"""

    __tablename__ = "df_mistake"
    __table_args__ = (
        Index("ix_df_mistake_user_space_subject", "user_id", "space_id", "subject_id"),
        # 一人一题只有一条错题记录：判分用 ON CONFLICT 靠它（reviewer #5）
        Index("uq_df_mistake_user_question", "user_id", "question_id", unique=True),
        Index("ix_df_mistake_mastery", "user_id", "mastery"),
        {"comment": "错题：question_id + 用户答错的记录 + 掌握度"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户")
    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("df_space.id", ondelete="CASCADE"), comment="所属空间"
    )
    subject_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("df_subject.id", ondelete="SET NULL"),
        nullable=True,
        comment="所属科目（冗余自 question，方便按科目筛）",
    )
    question_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("df_question.id", ondelete="CASCADE"), comment="哪道题"
    )
    wrong_answer: Mapped[str] = mapped_column(
        Text, default="", server_default="", comment="用户当时选了什么（文本，便于非单选扩展）"
    )
    wrong_count: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", comment="答错次数"
    )
    # 掌握度 0~3：0=没掌握（刚错），3=已经能稳定做对
    mastery: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="掌握度 0~3"
    )
    last_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="上次复习时间（NULL = 还没复习过）"
    )
    # 间隔复习（2026-11-28，参考 408-quiz / SM-2）：到点才进「今日待复习」
    next_review_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="下次该复习的时间（NULL = 立即）"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="首次答错时间"
    )