"""decouple conversation checkpoint thread_id from autoincrement id

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa

revision = "a7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("df_conversation", sa.Column("thread_id", sa.String(length=64), nullable=True))
    # 旧数据每个会话生成一个 UUID hex；不用扩展，md5 足够
    op.execute(
        "UPDATE df_conversation "
        "SET thread_id = md5(random()::text || clock_timestamp()::text || id::text) "
        "WHERE thread_id IS NULL"
    )
    # 把现有 checkpoint 的 thread_id 从旧的自增 id 映射到新 UUID，保留会话历史
    for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
        op.execute(
            f"UPDATE {table} t SET thread_id = c.thread_id "
            f"FROM df_conversation c WHERE t.thread_id = c.id::text"
        )
    op.alter_column(
        "df_conversation", "thread_id", existing_type=sa.String(length=64), nullable=False
    )
    op.create_index(
        "uq_df_conversation_thread_id", "df_conversation", ["thread_id"], unique=True
    )


def downgrade() -> None:
    # 先把 checkpoint 映射回旧 id，再删列（否则旧代码找不到历史）
    for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
        op.execute(
            f"UPDATE {table} t SET thread_id = c.id::text "
            f"FROM df_conversation c WHERE t.thread_id = c.thread_id"
        )
    op.drop_index("uq_df_conversation_thread_id", table_name="df_conversation")
    op.drop_column("df_conversation", "thread_id")