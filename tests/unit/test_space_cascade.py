"""空间删除的级联约束（2026-11-29）。

用户反馈："直接把表设置关联，删的时候连带删除不就行了？" —— 对。
但在此之前 `df_document` / `df_document_chunk` / `df_study_plan` / `df_study_record` / `df_memory`
的 `space_id` 只是裸列，删空间会留下孤儿行。

这里守住"元数据层面必须声明 CASCADE"，迁移漏了/模型漏了都会红。
"""

from types import SimpleNamespace

from deepfocus.models import (
    Conversation,
    Document,
    DocumentChunk,
    Memory,
    Mistake,
    Question,
    Space,
    StudyPlan,
    StudyRecord,
    Subject,
)
from deepfocus.services.space_service import (
    DEFAULT_SPACE_NAME,
    LEGACY_DEFAULT_SPACE_NAME,
    _is_default_space,
)


def _space_fk(model):
    fks = [
        fk
        for col in model.__table__.columns
        if col.name == "space_id"
        for fk in col.foreign_keys
    ]
    return fks[0] if fks else None


def test_space_scoped_tables_cascade_from_space():
    """这些表都必须有 space_id → df_space 的外键，且 CASCADE。"""
    models = [Conversation, Document, StudyPlan, StudyRecord, Memory, Question, Mistake, Subject]
    missing = []
    for m in models:
        fk = _space_fk(m)
        if fk is None:
            missing.append(f"{m.__tablename__}: 没有 space_id 外键")
        elif fk.column.table is not Space.__table__:
            missing.append(f"{m.__tablename__}: 外键指向 {fk.column.table.name}")
        elif (fk.ondelete or "").upper() != "CASCADE":
            missing.append(f"{m.__tablename__}: ondelete={fk.ondelete}")
    assert not missing, "空间级联缺失：\n" + "\n".join(missing)


def test_document_chunk_cascades_with_document():
    """分块没有 document_id，靠 (user_id, space_id, source_name) 复合外键级联。"""
    fks = [
        fk
        for col in DocumentChunk.__table__.columns
        for fk in col.foreign_keys
        if fk.column.table is Document.__table__
    ]
    assert fks, "df_document_chunk 没有指向 df_document 的外键（删文档会留孤儿分块）"
    assert any((fk.ondelete or "").upper() == "CASCADE" for fk in fks), "分块外键必须是 CASCADE"
    cols = {
        fk.parent.name
        for col in DocumentChunk.__table__.columns
        for fk in col.foreign_keys
        if fk.column.table is Document.__table__
    }
    assert {"user_id", "space_id", "source_name"} <= cols, f"复合键列不全：{cols}"


def test_default_space_name_does_not_collide_with_subject_bucket():
    """2026-11-30：默认空间从「未分类」改名「默认空间」——不能再和科目虚拟桶撞名。"""
    assert DEFAULT_SPACE_NAME == "默认空间"
    assert DEFAULT_SPACE_NAME != "未分类"
    assert LEGACY_DEFAULT_SPACE_NAME == "未分类"


def test_legacy_default_space_is_still_protected():
    """迁移没跑到/撞名没改成时，旧名「未分类」仍要被当成默认空间保护（不能删）。"""
    assert _is_default_space(SimpleNamespace(name="默认空间")) is True
    assert _is_default_space(SimpleNamespace(name="未分类")) is True
    assert _is_default_space(SimpleNamespace(name="考研")) is False