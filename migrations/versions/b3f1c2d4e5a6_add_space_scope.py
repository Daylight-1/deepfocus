"""space 作用域：给文档/分块/打卡/计划加 space_id（2026-11-26）

背景：把「学习空间」从"会话文件夹"升级成**记忆边界**（工作区）。一个空间里可以有任意科目，
资料、打卡、计划都归空间，检索只在空间内做。

为什么分三步而不是一条 ALTER：
  1. 先加**可空**列 —— 大表加 NOT NULL 需要 default，直接加会锁表；
  2. 回填到每个用户的「未分类」空间（老数据不能丢，也不能让人凭空少 82 篇资料）；
  3. 再设 NOT NULL + 换唯一约束（文档改为「同一空间内文件名唯一」）。

回填策略（A 方案，用户 2026-11-26 定）：老数据全部进「未分类」，之后用"移动到空间"整理。

Revision ID: b3f1c2d4e5a6
Revises: f7d117f822c5
"""

from alembic import op
import sqlalchemy as sa

revision = "b3f1c2d4e5a6"
down_revision = "f7d117f822c5"
branch_labels = None
depends_on = None

DEFAULT_SPACE_NAME = "未分类"
TABLES = ("df_document", "df_document_chunk", "df_study_record", "df_study_plan")


def upgrade() -> None:
    # ① 每个用户建一个「未分类」空间（已存在就跳过）
    op.execute(
        sa.text(
            "insert into df_space (user_id, name) "
            "select id, :name from df_user "
            "on conflict do nothing"
        ).bindparams(name=DEFAULT_SPACE_NAME)
    )

    # ② 加可空列
    for table in TABLES:
        op.add_column(table, sa.Column("space_id", sa.BigInteger(), nullable=True))

    # ③ 回填
    for table in TABLES:
        op.execute(
            sa.text(
                f"update {table} t set space_id = ("
                "  select s.id from df_space s "
                "  where s.user_id = t.user_id and s.name = :name "
                "  limit 1"
                ") where t.space_id is null"
            ).bindparams(name=DEFAULT_SPACE_NAME)
        )

    # ④ 设 NOT NULL + 索引
    for table in TABLES:
        op.alter_column(table, "space_id", nullable=False)
        op.create_index(f"ix_{table}_user_space", table, ["user_id", "space_id"])

    # ⑤ 计划：一周一份生效 —— 改成「每个空间每周一份」
    op.drop_index("uq_df_study_plan_user_week_approved", table_name="df_study_plan")
    op.create_index(
        "uq_df_study_plan_user_space_week_approved",
        "df_study_plan",
        ["user_id", "space_id", "week_start"],
        unique=True,
        postgresql_where=sa.text("status = 'approved'"),
    )

    # ⑥ 文档：同一空间内文件名唯一（不同空间可以重名）
    op.drop_constraint("uq_df_document_user_source", "df_document", type_="unique")
    op.create_unique_constraint(
        "uq_df_document_user_space_source",
        "df_document",
        ["user_id", "space_id", "source_name"],
    )


def downgrade() -> None:
    op.drop_index("uq_df_study_plan_user_space_week_approved", table_name="df_study_plan")
    op.create_index(
        "uq_df_study_plan_user_week_approved",
        "df_study_plan",
        ["user_id", "week_start"],
        unique=True,
        postgresql_where=sa.text("status = 'approved'"),
    )
    op.drop_constraint("uq_df_document_user_space_source", "df_document", type_="unique")
    op.create_unique_constraint(
        "uq_df_document_user_source",
        "df_document",
        ["user_id", "source_name"],
    )
    for table in TABLES:
        op.drop_index(f"ix_{table}_user_space", table_name=table)
        op.drop_column(table, "space_id")