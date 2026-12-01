"""入库顺序回归：chunk 有指向 document 的复合外键，document 必须先写。"""

import pytest

from deepfocus.services.rag import store


async def test_ingest_document_writes_parent_before_chunks(monkeypatch):
    order = []

    async def fake_upsert(*args, **kwargs):
        order.append("upsert")

    async def fake_delete(*args, **kwargs):
        order.append("delete")

    async def fake_insert(*args, **kwargs):
        order.append("insert")

    monkeypatch.setattr(store.document_repo, "upsert", fake_upsert)
    monkeypatch.setattr(store.document_chunk_repo, "delete_by_source", fake_delete)
    monkeypatch.setattr(store.document_chunk_repo, "insert_many", fake_insert)
    monkeypatch.setattr(
        store, "get_rag_settings",
        lambda: type("S", (), {"db_insert_batch_size": 10})(),
    )

    await store.ingest_document(
        object(), 1, 9, "新笔记.md",
        [{"content": "正文", "heading": "标题"}],
        [[0.0] * 1024],
        raw_text="正文",
    )

    assert order[:3] == ["upsert", "delete", "insert"], (
        "必须先写 df_document，再删/插 chunk；否则新笔记会触发 "
        "fk_df_document_chunk_document 外键错误"
    )