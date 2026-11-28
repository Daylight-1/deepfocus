"""add meta jsonb to df_message

Revision ID: c6d7e8f9a1b2
Revises: b5c6d7e8f9a1
Create Date: 2026-11-28

聊天里的"出题卡片"必须能刷新后恢复：题目只在前端内存里，重进对话就没了。
把 `{quiz:[...], explain:"..."}` 挂在消息上（不污染正文）。
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c6d7e8f9a1b2"
down_revision = "b5c6d7e8f9a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "df_message",
        sa.Column("meta", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )


def downgrade() -> None:
    op.drop_column("df_message", "meta")