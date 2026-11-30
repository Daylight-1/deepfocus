"""题库：AI 从笔记出的题（df_question）+ 答错沉淀的错题（df_mistake）。

为什么两张表而不是一张：
  - `df_question` 是"题目本身"（可以反复做、可以共享给同一科目的复习）；
  - `df_mistake` 是"我答错过它"这件事（掌握度、答错次数、上次复习时间都挂在这里）。
  合成一张会让"同一道题错两次"无处可放。

2026-11-28：题库是 **AI 出的题**（从该科目的笔记片段生成），不是手工录入为主。
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class Question(Base):
    """一道题（AI 生成）。选项与答案都存 JSON，便于以后扩题型。"""

    __tablename__ = "df_question"
    __table_args__ = (
        Index("ix_df_question_user_space_subject", "user_id", "space_id", "subject_id"),
        Index("ix_df_question_created", "user_id", "created_at"),
        Index("ix_df_question_subject_type", "subject_id", "question_type"),
        # 按知识点标签筛题：JSONB 数组用 GIN，`knowledge_tags @> '["B+树"]'` 才走得动
        Index("ix_df_question_tags_gin", "knowledge_tags", postgresql_using="gin"),
        {"comment": "AI 出的题：题型 + 题干 + 选项 + 答案 + 解析，带出处 chunk 和知识点标签"},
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
    # 2026-11-30：题型。老题默认 single；以后 multiple / true_false / fill / short / calc
    question_type: Mapped[str] = mapped_column(
        String(16), default="single", server_default="single",
        comment="题型：single / multiple / true_false / fill / short / calc",
    )
    # 单选题：options 是 4 个字符串，answer_index 是正确项的下标（0~3）
    stem: Mapped[str] = mapped_column(Text, comment="题干")
    options: Mapped[list] = mapped_column(JSONB, comment="选项列表，如 ['A…','B…','C…','D…']")
    answer_index: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="单选/判断的正确下标；多选为 NULL（看 answer.indices）"
    )
    # 统一答案（2026-11-30）：single={"index":2} / multiple={"indices":[0,2]}
    # true_false={"value":true} / fill={"blanks":[["B+树","B+ 树"]]}
    answer: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True, comment="按题型的结构化答案；老题由 answer_index 回填"
    )
    knowledge_tags: Mapped[list] = mapped_column(
        JSONB, default=list, server_default="[]",
        comment="知识点标签 1~3 个，如 ['B+树','索引']；GIN 索引",
    )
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


class QuestionAttempt(Base):
    """一次作答（2026-11-30）。

    为什么单独一张表：
      - 简答题判分要调模型，不能每次讲评再判一次；把本次得分/反馈存下来，
        聊天讲评按 `attempt_id` 直接读，避免重复调用（也顺便留下作答历史）；
      - 客观题也记，后面做"答题历史/正确率"不用再改表。
    """

    __tablename__ = "df_question_attempt"
    __table_args__ = (
        Index("ix_df_question_attempt_user_question", "user_id", "question_id"),
        Index("ix_df_question_attempt_user_created", "user_id", "created_at"),
        {"comment": "每次作答：原始作答 + 判分（简答的 rubric 结果也在这里）"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="所属用户")
    space_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("df_space.id", ondelete="CASCADE"), comment="所属空间"
    )
    subject_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("df_subject.id", ondelete="SET NULL"), nullable=True,
        comment="所属科目",
    )
    question_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("df_question.id", ondelete="CASCADE"), comment="哪道题"
    )
    answer: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default="{}", comment="用户原始作答 payload"
    )
    correct: Mapped[bool] = mapped_column(Boolean, comment="是否算答对（简答按得分率）")
    score: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="简答得分；客观题为 NULL"
    )
    max_score: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="简答满分；客观题为 NULL"
    )
    feedback: Mapped[str] = mapped_column(
        Text, default="", server_default="", comment="阅卷反馈（简答）"
    )
    points: Mapped[list] = mapped_column(
        JSONB, default=list, server_default="[]", comment="逐采分点结果（简答/计算）"
    )
    final_ok: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, comment="计算题最终答案是否与标准答案等价（SymPy）"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="作答时间"
    )