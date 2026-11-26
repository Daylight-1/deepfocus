"""空间内的科目表（df_subject）。

背景：科目之前只是打卡/计划里的自由文本，会出现「LangGraph / langgraph」各算一遍的问题；
空间升级成记忆边界之后，科目是该空间内的分类，需要能新建/删除。

Revision ID: d5f6a7b8c9e0
Revises: c4e5d6f7a8b9
"""

from alembic import op
import sqlalchemy as sa

revision = "d5f6a7b8c9e0"
down_revision = "c4e5d6f7a8b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "df_subject",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("space_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["space_id"], ["df_space.id"],
            name="fk_df_subject_space_id_df_space", ondelete="CASCADE",
        ),
        sa.UniqueConstraint("user_id", "space_id", "name", name="uq_df_subject_user_space_name"),
        comment="空间内的科目：打卡/计划/统计按它聚合",
    )
    op.create_index("ix_df_subject_user_space", "df_subject", ["user_id", "space_id"])


def downgrade() -> None:
    op.drop_index("ix_df_subject_user_space", table_name="df_subject")
    op.drop_table("df_subject")