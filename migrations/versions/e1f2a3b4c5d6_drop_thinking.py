"""删掉「思考」整套的两个字段（thinking_enabled / thinking_level）。

为什么删（2026-11-27）：生成模型换成 deepseek-v4.1-flash-1017，它不返回
`reasoning_content`，所以「推理开关 + 档位 + 思考过程面板」全部失去消费方。
留着死字段只会让下一个读表的人以为还有这个功能。

Revision ID: e1f2a3b4c5d6
Revises: d1e2f3a4b5c6
"""

import sqlalchemy as sa
from alembic import op

revision = "e1f2a3b4c5d6"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("df_user_setting", "thinking_enabled")
    op.drop_column("df_user_setting", "thinking_level")


def downgrade() -> None:
    op.add_column(
        "df_user_setting",
        sa.Column("thinking_enabled", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "df_user_setting",
        sa.Column("thinking_level", sa.String(10), server_default="medium", nullable=False),
    )