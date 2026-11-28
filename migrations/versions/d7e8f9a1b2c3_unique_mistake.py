"""add unique constraint on df_mistake (user_id, question_id)

Revision ID: d7e8f9a1b2c3
Revises: c6d7e8f9a1b2
Create Date: 2026-11-28

reviewer #5：`answer_question` 是"先查后写"，两个并发作答会插两条错题行
（错题本出现重复题、wrong_count/mastery 分裂）。
先按 id 去重（留最大 id），再建唯一索引。
"""

import sqlalchemy as sa
from alembic import op

revision = "d7e8f9a1b2c3"
down_revision = "c6d7e8f9a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1) 去重：同一 (user_id, question_id) 只留 id 最大的那条
    op.execute(
        """
        DELETE FROM df_mistake a
        USING df_mistake b
        WHERE a.user_id = b.user_id
          AND a.question_id = b.question_id
          AND a.id < b.id
        """
    )
    # 2) 唯一约束（upsert 的冲突目标）
    op.create_index(
        "uq_df_mistake_user_question",
        "df_mistake",
        ["user_id", "question_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_df_mistake_user_question", table_name="df_mistake")