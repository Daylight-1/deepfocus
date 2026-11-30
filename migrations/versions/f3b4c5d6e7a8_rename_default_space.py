"""rename default space 未分类 -> 默认空间

Revision ID: f3b4c5d6e7a8
Revises: e8f9a1b2c3d4
Create Date: 2026-11-30

2026-11-30：默认空间叫「未分类」，和科目里的虚拟桶「未分类」撞名——
面包屑「未分类 › 计划」和左侧科目「未分类」并排出现，用户分不清是两层。
这里只改默认空间的名字；科目那边的「未分类」是 `subject_id IS NULL` 的展示名，不动。

⚠️ 不硬改：如果某用户已经有一个叫「默认空间」的空间（唯一键 user_id+name），
跳过这一行；`space_service.ensure_default_space` 会按旧名兜底，不会凭空再建一个。
"""

from alembic import op

revision = "f3b4c5d6e7a8"
down_revision = "e8f9a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE df_space AS s
        SET name = '默认空间'
        WHERE s.name = '未分类'
          AND NOT EXISTS (
            SELECT 1 FROM df_space AS t
            WHERE t.user_id = s.user_id AND t.name = '默认空间'
          )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE df_space AS s
        SET name = '未分类'
        WHERE s.name = '默认空间'
          AND NOT EXISTS (
            SELECT 1 FROM df_space AS t
            WHERE t.user_id = s.user_id AND t.name = '未分类'
          )
        """
    )