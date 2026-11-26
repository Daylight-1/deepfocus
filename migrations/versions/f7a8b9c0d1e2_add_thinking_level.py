"""给用户设置加思考强度（thinking_level）。

Revision ID: f7a8b9c0d1e2
Revises: e6a7b8c9d0f1
"""

from alembic import op
import sqlalchemy as sa

revision = "f7a8b9c0d1e2"
down_revision = "e6a7b8c9d0f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "df_user_setting",
        sa.Column("thinking_level", sa.String(length=10), server_default="medium", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("df_user_setting", "thinking_level")
