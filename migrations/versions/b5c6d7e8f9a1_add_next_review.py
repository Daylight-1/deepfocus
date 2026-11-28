"""add next_review_at to df_mistake

Revision ID: b5c6d7e8f9a1
Revises: a4b5c6d7e8f9
Create Date: 2026-11-28

间隔复习（参考 408-quiz / SM-2 的简化版）：
答错 → 明天再来；答对 → 按掌握度取 1/3/7/14/30/60 天。
"""

import sqlalchemy as sa
from alembic import op

revision = "b5c6d7e8f9a1"
down_revision = "a4b5c6d7e8f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "df_mistake",
        sa.Column("next_review_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_df_mistake_next_review", "df_mistake", ["user_id", "next_review_at"])


def downgrade() -> None:
    op.drop_index("ix_df_mistake_next_review", table_name="df_mistake")
    op.drop_column("df_mistake", "next_review_at")