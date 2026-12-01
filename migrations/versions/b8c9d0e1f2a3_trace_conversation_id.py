"""add df_trace.conversation_id for per-conversation tool attribution

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("df_trace", sa.Column("conversation_id", sa.BigInteger(), nullable=True))
    op.create_index(
        "ix_df_trace_user_conversation_created",
        "df_trace",
        ["user_id", "conversation_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_df_trace_user_conversation_created", table_name="df_trace")
    op.drop_column("df_trace", "conversation_id")