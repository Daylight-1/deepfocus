"""用户设置表（df_user_setting）。

Revision ID: e6a7b8c9d0f1
Revises: d5f6a7b8c9e0
"""

from alembic import op
import sqlalchemy as sa

revision = "e6a7b8c9d0f1"
down_revision = "d5f6a7b8c9e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "df_user_setting",
        sa.Column("user_id", sa.BigInteger(), primary_key=True),
        sa.Column("llm_api_key", sa.Text(), nullable=True),
        sa.Column("llm_base_url", sa.String(length=255), nullable=True),
        sa.Column("llm_model", sa.String(length=80), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        comment="用户设置：自带模型 Key 等（Key 加密存储）",
    )


def downgrade() -> None:
    op.drop_table("df_user_setting")