"""设置加「是否允许推理」（thinking_enabled）。

设置页只管开关；具体档位（off/low/medium/high）在聊天输入框里选。

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
"""

from alembic import op
import sqlalchemy as sa

revision = "b9c0d1e2f3a4"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "df_user_setting",
        sa.Column("thinking_enabled", sa.Boolean(), server_default="true", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("df_user_setting", "thinking_enabled")
