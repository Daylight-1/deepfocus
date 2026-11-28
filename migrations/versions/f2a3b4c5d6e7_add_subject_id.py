"""add subject_id to conversation / document / plan / study_record

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-11-28

2026-11-28：科目升为主组织维度（侧栏按科目分文件夹）。
四张业务表都加 `subject_id`（可空 = 未分类），外键 ON DELETE SET NULL ——
删科目不该连内容一起删。
"""

import sqlalchemy as sa
from alembic import op

revision = "f2a3b4c5d6e7"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None

TABLES = ("df_conversation", "df_document", "df_study_plan", "df_study_record")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(
            table,
            sa.Column(
                "subject_id",
                sa.BigInteger(),
                nullable=True,
                comment="所属科目（NULL = 未分类）；科目删除时置空",
            ),
        )
        op.create_foreign_key(
            f"fk_{table}_subject_id",
            table,
            "df_subject",
            ["subject_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_index(f"ix_{table}_subject_id", table, ["subject_id"])


def downgrade() -> None:
    for table in TABLES:
        op.drop_index(f"ix_{table}_subject_id", table_name=table)
        op.drop_constraint(f"fk_{table}_subject_id", table, type_="foreignkey")
        op.drop_column(table, "subject_id")