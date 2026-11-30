"""add df_question_attempt.final_ok

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "df_question_attempt",
        sa.Column("final_ok", sa.Boolean(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("df_question_attempt", "final_ok")