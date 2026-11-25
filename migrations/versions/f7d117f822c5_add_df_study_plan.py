"""add df_study_plan

Revision ID: f7d117f822c5
Revises: 09ad02c8802a
Create Date: 2026-11-25 21:05:30.122298

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'f7d117f822c5'
down_revision: Union[str, Sequence[str], None] = '09ad02c8802a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'df_study_plan',
        sa.Column('id', sa.BigInteger(), nullable=False, comment='主键'),
        sa.Column('user_id', sa.BigInteger(), nullable=False, comment='所属用户（租户隔离键，来自 JWT 的 sub）'),
        sa.Column('week_start', sa.Date(), nullable=False, comment='计划起始周（通常是周一）'),
        sa.Column('days', postgresql.JSONB(astext_type=sa.Text()), nullable=False, comment='计划正文：[{date, dow, items:[{subject, minutes, reason}]}]'),
        sa.Column('note', sa.Text(), server_default='', nullable=False, comment='汇总说明，如「总计 8.2 小时」'),
        sa.Column('status', sa.String(length=20), server_default='approved', nullable=False, comment='approved / superseded（draft 预留，当前不写）'),
        sa.Column('thread_id', sa.String(length=80), nullable=True, comment='= str(conversation_id)，计划在哪次对话里生成'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False, comment='创建时间'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_df_study_plan')),
        comment='学习计划：同一用户同一周最多一份生效计划（部分唯一索引保证）'
    )
    # 部分唯一索引：被 superseded 的旧计划要能留在表里，所以只约束 status='approved' 的行
    op.create_index(
        'uq_df_study_plan_user_week_approved',
        'df_study_plan',
        ['user_id', 'week_start'],
        unique=True,
        postgresql_where=sa.text("status = 'approved'"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_df_study_plan_user_week_approved', table_name='df_study_plan')
    op.drop_table('df_study_plan')
