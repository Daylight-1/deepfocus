"""cascade foreign keys for space-scoped tables

Revision ID: e8f9a1b2c3d4
Revises: d7e8f9a1b2c3
Create Date: 2026-11-29

reviewer / 用户 2026-11-29：`df_space` 删除后，资料 / 分块 / 计划 / 打卡 / 记忆
都会变成孤儿行（它们的 `space_id` 只是裸列）。
这里补上外键 + `ON DELETE CASCADE`，让"删空间"变成一次 `DELETE FROM df_space`。

同时还补了 `df_document_chunk → df_document` 的复合外键
（两者靠 `(user_id, space_id, source_name)` 关联，之前删文档要手动删分块）。
"""

import sqlalchemy as sa
from alembic import op

revision = "e8f9a1b2c3d4"
down_revision = "d7e8f9a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0) 先清孤儿（有孤儿时加外键会直接失败）
    op.execute(
        "DELETE FROM df_document_chunk c WHERE NOT EXISTS ("
        "  SELECT 1 FROM df_document d WHERE d.user_id = c.user_id"
        "  AND d.space_id = c.space_id AND d.source_name = c.source_name)"
    )
    op.execute(
        "DELETE FROM df_document_chunk c WHERE NOT EXISTS (SELECT 1 FROM df_space s WHERE s.id = c.space_id)"
    )
    for tbl in ("df_document", "df_study_plan", "df_study_record"):
        op.execute(
            f"DELETE FROM {tbl} t WHERE NOT EXISTS (SELECT 1 FROM df_space s WHERE s.id = t.space_id)"
        )
    op.execute(
        "DELETE FROM df_memory m WHERE m.space_id IS NOT NULL"
        " AND NOT EXISTS (SELECT 1 FROM df_space s WHERE s.id = m.space_id)"
    )

    # 1) 空间 → 资料 / 计划 / 打卡 / 记忆
    op.create_foreign_key(
        "fk_df_document_space_id_df_space",
        "df_document",
        "df_space",
        ["space_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_df_study_plan_space_id_df_space",
        "df_study_plan",
        "df_space",
        ["space_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_df_study_record_space_id_df_space",
        "df_study_record",
        "df_space",
        ["space_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_df_memory_space_id_df_space",
        "df_memory",
        "df_space",
        ["space_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # 2) 文档 → 分块（复合键，靠 df_document 的唯一约束）
    op.create_foreign_key(
        "fk_df_document_chunk_document",
        "df_document_chunk",
        "df_document",
        ["user_id", "space_id", "source_name"],
        ["user_id", "space_id", "source_name"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_df_document_chunk_document", "df_document_chunk", type_="foreignkey")
    for tbl in ("df_memory", "df_study_record", "df_study_plan", "df_document"):
        op.drop_constraint(f"fk_{tbl}_space_id_df_space", tbl, type_="foreignkey")