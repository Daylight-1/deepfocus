"""用户设置加 model_group：给当前 Key 下的模型打标签（如「阿里」）。

Revision ID: d1e2f3a4b5c6
Revises: c0d1e2f3a4b5
"""

from alembic import op
import sqlalchemy as sa

revision = "d1e2f3a4b5c6"
down_revision = "c0d1e2f3a4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("df_user_setting", sa.Column("model_group", sa.String(length=40), nullable=True))


def downgrade() -> None:
    op.drop_column("df_user_setting", "model_group")
