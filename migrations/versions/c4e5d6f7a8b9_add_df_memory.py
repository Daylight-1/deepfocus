"""Agent 记忆表（df_memory）：global / space / session 三层作用域。

为什么单独一张表而不是塞进 df_message：
  记忆是**提炼后的一句话结论**，要跨会话复用；消息是原文，两者生命周期、检索方式都不同。

Revision ID: c4e5d6f7a8b9
Revises: b3f1c2d4e5a6
"""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from deepfocus.core.contracts import DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS

revision = "c4e5d6f7a8b9"
down_revision = "b3f1c2d4e5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "df_memory",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("scope", sa.String(length=10), nullable=False),
        sa.Column("space_id", sa.BigInteger(), nullable=True),
        sa.Column("conversation_id", sa.BigInteger(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS), nullable=True),
        sa.Column("source_refs", sa.dialects.postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("confidence", sa.Float(), server_default="0.8", nullable=False),
        sa.Column("importance", sa.Integer(), server_default="3", nullable=False),
        sa.Column("status", sa.String(length=12), server_default="active", nullable=False),
        sa.Column("supersedes_id", sa.BigInteger(), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        comment="Agent 记忆：提炼后的事实/偏好/决策，按 global/space/session 三层隔离",
    )
    op.create_index("ix_df_memory_scope", "df_memory", ["user_id", "scope", "space_id"])
    op.create_index("ix_df_memory_space", "df_memory", ["user_id", "space_id"])
    op.create_index("ix_df_memory_session", "df_memory", ["user_id", "conversation_id"])


def downgrade() -> None:
    op.drop_index("ix_df_memory_session", table_name="df_memory")
    op.drop_index("ix_df_memory_space", table_name="df_memory")
    op.drop_index("ix_df_memory_scope", table_name="df_memory")
    op.drop_table("df_memory")