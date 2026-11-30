"""add df_question_attempt

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "df_question_attempt",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("space_id", sa.BigInteger(), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=True),
        sa.Column("question_id", sa.BigInteger(), nullable=False),
        sa.Column("answer", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("correct", sa.Boolean(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("max_score", sa.Integer(), nullable=True),
        sa.Column("feedback", sa.Text(), server_default="", nullable=False),
        sa.Column("points", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["space_id"], ["df_space.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject_id"], ["df_subject.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["question_id"], ["df_question.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_df_question_attempt_user_question",
        "df_question_attempt",
        ["user_id", "question_id"],
    )
    op.create_index(
        "ix_df_question_attempt_user_created",
        "df_question_attempt",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_df_question_attempt_user_created", table_name="df_question_attempt")
    op.drop_index("ix_df_question_attempt_user_question", table_name="df_question_attempt")
    op.drop_table("df_question_attempt")