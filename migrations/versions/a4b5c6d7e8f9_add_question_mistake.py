"""add df_question / df_mistake

Revision ID: a4b5c6d7e8f9
Revises: f2a3b4c5d6e7
Create Date: 2026-11-28

2026-11-28：题库是 **AI 出题** —— 从某科目的笔记片段生成单选题，
答错自动沉淀到错题本（掌握度 0~3）。
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a4b5c6d7e8f9"
down_revision = "f2a3b4c5d6e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "df_question",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("space_id", sa.BigInteger(), sa.ForeignKey("df_space.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), sa.ForeignKey("df_subject.id", ondelete="SET NULL"), nullable=True),
        sa.Column("stem", sa.Text(), nullable=False),
        sa.Column("options", postgresql.JSONB(), nullable=False),
        sa.Column("answer_index", sa.Integer(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False, server_default=""),
        sa.Column("difficulty", sa.String(10), nullable=False, server_default="normal"),
        sa.Column("source_doc_id", sa.BigInteger(), sa.ForeignKey("df_document.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_heading", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        comment="AI 出的题",
    )
    op.create_index("ix_df_question_user_space_subject", "df_question", ["user_id", "space_id", "subject_id"])
    op.create_index("ix_df_question_created", "df_question", ["user_id", "created_at"])

    op.create_table(
        "df_mistake",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("space_id", sa.BigInteger(), sa.ForeignKey("df_space.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), sa.ForeignKey("df_subject.id", ondelete="SET NULL"), nullable=True),
        sa.Column("question_id", sa.BigInteger(), sa.ForeignKey("df_question.id", ondelete="CASCADE"), nullable=False),
        sa.Column("wrong_answer", sa.Text(), nullable=False, server_default=""),
        sa.Column("wrong_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("mastery", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        comment="错题：掌握度与复习状态",
    )
    op.create_index("ix_df_mistake_user_space_subject", "df_mistake", ["user_id", "space_id", "subject_id"])
    op.create_index("ix_df_mistake_mastery", "df_mistake", ["user_id", "mastery"])


def downgrade() -> None:
    op.drop_index("ix_df_mistake_mastery", table_name="df_mistake")
    op.drop_index("ix_df_mistake_user_space_subject", table_name="df_mistake")
    op.drop_table("df_mistake")
    op.drop_index("ix_df_question_created", table_name="df_question")
    op.drop_index("ix_df_question_user_space_subject", table_name="df_question")
    op.drop_table("df_question")