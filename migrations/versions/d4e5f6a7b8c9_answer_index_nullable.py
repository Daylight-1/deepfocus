"""make df_question.answer_index nullable

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-11-30

多选没有单一 answer_index（答案在 `answer.indices`）；判断题仍写 0/1 方便老前端。
"""

from alembic import op
import sqlalchemy as sa

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "df_question", "answer_index", existing_type=sa.Integer(), nullable=True
    )


def downgrade() -> None:
    # 回滚前先把多选的 NULL 补成 0，否则加 NOT NULL 会失败
    op.execute("UPDATE df_question SET answer_index = 0 WHERE answer_index IS NULL")
    op.alter_column(
        "df_question", "answer_index", existing_type=sa.Integer(), nullable=False
    )