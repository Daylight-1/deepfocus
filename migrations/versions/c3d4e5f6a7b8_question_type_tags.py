"""question type, structured answer, knowledge tags

Revision ID: c3d4e5f6a7b8
Revises: f3b4c5d6e7a8
Create Date: 2026-11-30

2026-11-30：题库从"单选 + answer_index"扩成"题型 + 结构化答案 + 知识点标签"。

- `question_type`：老题默认 single；
- `answer`：single={"index":2}、multiple={"indices":[0,2]}、true_false={"value":true}、
  fill={"blanks":[["B+树","B+ 树"]]}；老题由 answer_index 回填；
- `knowledge_tags`：JSONB 数组 + GIN，按标签筛题用 `@>`；
- `answer_index` **保留**：老代码/老前端还要读，新写入单选的题两边都写，等全迁完再议废弃。
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c3d4e5f6a7b8"
down_revision = "f3b4c5d6e7a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "df_question",
        sa.Column("question_type", sa.String(length=16), server_default="single", nullable=False),
    )
    op.add_column(
        "df_question",
        sa.Column("answer", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "df_question",
        sa.Column(
            "knowledge_tags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    # 老题：单选答案回填成结构化 JSON（不改 answer_index，双写一段兼容期）
    op.execute(
        "UPDATE df_question SET answer = jsonb_build_object('index', answer_index) "
        "WHERE answer IS NULL"
    )
    op.create_index(
        "ix_df_question_subject_type", "df_question", ["subject_id", "question_type"]
    )
    op.create_index(
        "ix_df_question_tags_gin", "df_question", ["knowledge_tags"], postgresql_using="gin"
    )


def downgrade() -> None:
    op.drop_index("ix_df_question_tags_gin", table_name="df_question")
    op.drop_index("ix_df_question_subject_type", table_name="df_question")
    op.drop_column("df_question", "knowledge_tags")
    op.drop_column("df_question", "answer")
    op.drop_column("df_question", "question_type")