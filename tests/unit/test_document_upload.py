"""异步入库：收下 / 处理 / 失败 / 重试（不连库、不调 embedding）。

钉四件事：
  1. `accept_upload` 只收下：落盘 + 建 pending 行 + 入队，**不解析**；
  2. 同名文件已在排队/处理中 → 复用那一行，不重复起任务（否则同一篇被两次 embedding）；
  3. `process_document` 抢锁失败就什么都不干（重复入队 / 重启后两个 worker 抢同一行）；
  4. 处理失败 → 写 `failed` + 原因，文件照样删掉（不然 uploads/ 无限长）。
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from deepfocus.core.exceptions import FileTooLarge, UnsupportedFormat
from deepfocus.services import document_service as ds
from deepfocus.services.ingest_states import PENDING


class FakeSession:
    """够用的假 session：记录执行过的 SQL，按文本决定返回什么。"""

    def __init__(self, job=None):
        self.job = job              # 抢锁成功时返回的行
        self.statements: list[str] = []
        self.params: list[dict] = []
        self.commits = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        pass

    async def refresh(self, obj):
        pass

    async def scalar(self, *a, **kw):
        return None

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.statements.append(sql)
        self.params.append(params or {})

        class _Result:
            rowcount = 1

            def __init__(self, job):
                self._job = job

            def mappings(self):
                outer = self

                class _M:
                    def first(self_inner):
                        return outer._job

                return _M()

            def scalar(self):
                # 写库前的状态复查（2026-12-09）：默认当作"仍是 processing"
                return "processing"

        return _Result(self.job if "RETURNING" in sql else None)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """把落盘目录、DB、队列都换成假的。

    `responses[name]` 是**按调用顺序**返回的队列：`accept_upload` 会查两次
    （先判是否在处理中，upsert 后再取回行），用队列才能表达"第一次没有、第二次有了"。
    """
    submitted: list[int] = []
    upserts: list[dict] = []
    responses: dict[str, list] = {}

    monkeypatch.setattr(ds, "UPLOAD_DIR", tmp_path / "uploads")

    async def fake_get_by_source(db, user_id, space_id, name):
        seq = responses.get(name) or []
        return seq.pop(0) if seq else None

    async def fake_upsert(db, user_id, space_id, source_name, **kwargs):
        upserts.append({"source_name": source_name, **kwargs})

    async def fake_default_space(db, user_id):
        return SimpleNamespace(id=7)

    async def fake_submit(doc_id):
        submitted.append(doc_id)

    monkeypatch.setattr(ds.document_repo, "get_by_source", fake_get_by_source)
    monkeypatch.setattr(ds.document_repo, "upsert", fake_upsert)
    monkeypatch.setattr(ds, "ensure_default_space", fake_default_space)
    monkeypatch.setattr(ds.ingest_queue, "submit", fake_submit)

    # accept_upload 末尾会 refresh 并读 doc.id：让 upsert 之后能查到行
    def make_doc(status=PENDING):
        return SimpleNamespace(id=42, status=status, space_id=7, source_name="a.md")

    return SimpleNamespace(
        tmp_path=tmp_path, submitted=submitted, upserts=upserts, responses=responses,
        make_doc=make_doc, monkeypatch=monkeypatch,
    )


async def test_accept_upload_stores_file_and_queues(env):
    doc = env.make_doc()
    env.responses["a.md"] = [None, doc]      # 第一次：没有同名文档；第二次：取回刚建的行

    result = await ds.accept_upload(FakeSession(), 1, "a.md", b"# hello", space_id=7)

    assert result is doc
    assert env.upserts and env.upserts[0]["status"] == PENDING
    assert env.upserts[0]["chunk_count"] == 0
    assert env.submitted == [42], "必须入队，否则这份资料永远不会被处理"
    path = ds._upload_path(7, "a.md")
    assert path.is_file() and path.read_bytes() == b"# hello"


async def test_accept_upload_reuses_row_when_already_running(env):
    """同名文件正在处理 → 直接返回那一行，不起第二个任务。"""
    existing = env.make_doc(status="processing")
    env.responses["a.md"] = [existing]

    result = await ds.accept_upload(FakeSession(), 1, "a.md", b"# again", space_id=7)

    assert result is existing
    assert env.upserts == [], "不该再次 upsert（会把正在处理的行重置）"
    assert env.submitted == [], "不该再入队（否则同一篇被两次 embedding）"
    # 2026-12-09：必须明确告诉调用方"这次上传没生效"，否则用户以为替换成功了
    assert getattr(result, "upload_notice", None), "复用行时缺少上传回执"
    assert "未生效" in result.upload_notice


async def test_accept_upload_requeues_after_done(env):
    """已经 done 的同名文件：允许重传覆盖（状态机里 DONE→PENDING 是显式允许的）。"""
    done = env.make_doc(status="done")
    fresh = env.make_doc()
    env.responses["a.md"] = [done, fresh]

    await ds.accept_upload(FakeSession(), 1, "a.md", b"# v2", space_id=7)

    assert env.upserts and env.upserts[0]["status"] == PENDING
    assert env.submitted == [42]


async def test_accept_upload_rejects_big_and_bad_format(env):
    with pytest.raises(FileTooLarge):
        await ds.accept_upload(FakeSession(), 1, "a.md", b"x" * (ds.MAX_UPLOAD_BYTES + 1), space_id=7)
    with pytest.raises(UnsupportedFormat):
        await ds.accept_upload(FakeSession(), 1, "a.exe", b"x", space_id=7)
    assert env.submitted == []


# ---------------------------------------------------------------- process_document


async def test_process_skips_when_lock_taken(env):
    """抢锁失败（别的 worker 已在处理）→ 不解析、不写库。"""
    called = []
    env.monkeypatch.setattr(ds, "parse_file", lambda p: called.append(p) or "正文")

    session = FakeSession(job=None)
    env.monkeypatch.setattr(ds, "SessionLocal", lambda: session)

    await ds.process_document(42)

    assert called == [], "抢不到锁还去解析，等于重复花 embedding 的钱"


async def test_process_success_writes_done_and_cleans_up(env):
    path = ds._upload_path(7, "a.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"# hello")

    env.monkeypatch.setattr(ds, "parse_file", lambda p: "# hello")

    async def fake_ingest(db, uid, sid, name, text, **kwargs):
        kwargs["on_progress"](1, 1)
        return SimpleNamespace(id=42), 0

    env.monkeypatch.setattr(ds, "ingest_text", fake_ingest)
    session = FakeSession(job={"id": 42, "user_id": 1, "space_id": 7, "source_name": "a.md",
                               "origin_filename": "a.md", "subject_id": None})
    env.monkeypatch.setattr(ds, "SessionLocal", lambda: session)

    await ds.process_document(42)

    assert any("status = :processing" in s for s in session.statements), "没有抢锁语句"
    assert not any("status = :failed" in s for s in session.statements), "成功后不该写 failed"
    assert not path.exists(), "处理完必须删原文件，否则 uploads/ 只会越来越大"
    assert ds.ingest_queue.progress_of(42) is None, "进度要清掉，别留在内存里"


async def test_process_failure_records_reason_and_keeps_file(env):
    """失败要**保留原文件**：删掉的话"重试"永远只能得到"请重新上传"，按钮等于摆设。"""
    path = ds._upload_path(7, "a.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"# hello")

    def boom(_p):
        raise RuntimeError("markitdown 挂了")

    env.monkeypatch.setattr(ds, "parse_file", boom)
    session = FakeSession(job={"id": 42, "user_id": 1, "space_id": 7, "source_name": "a.md",
                               "origin_filename": "a.md", "subject_id": None})
    env.monkeypatch.setattr(ds, "SessionLocal", lambda: session)

    await ds.process_document(42)

    failed = [s for s in session.statements if "status = :failed" in s]
    assert failed, "失败必须落库，而且原因要写进 error_message"
    assert any("markitdown" in str(p.get("message", "")) for p in session.params)
    assert path.is_file(), "失败时保留原文件，重试才有东西可处理"


async def test_process_missing_file_marks_failed(env):
    """文件被手工清掉了 → 明确报"请重新上传"，而不是抛到 worker 外面。"""
    env.monkeypatch.setattr(ds, "parse_file", lambda p: "正文")
    session = FakeSession(job={"id": 42, "user_id": 1, "space_id": 7, "source_name": "gone.md",
                               "origin_filename": None, "subject_id": None})
    env.monkeypatch.setattr(ds, "SessionLocal", lambda: session)

    await ds.process_document(42)

    assert any("status = :failed" in s for s in session.statements)
    assert any("重新上传" in str(p.get("message", "")) for p in session.params)


async def test_process_aborts_when_doc_deleted_while_processing(env):
    """回归（2026-12-09）：处理期间用户删了这篇 → 不能把已删的行复活。

    旧实现：`ingest_text` 按 source_name upsert，删掉的行会被 INSERT 回来（新 id、旧内容），
    而且成功后还会把用户可能刚重传的新文件 unlink 掉。
    """
    path = ds._upload_path(7, "a.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"# hello")

    env.monkeypatch.setattr(ds, "parse_file", lambda p: "# hello")
    called = []

    async def fake_ingest(*a, **kw):
        called.append(1)
        return SimpleNamespace(id=42), 0

    env.monkeypatch.setattr(ds, "ingest_text", fake_ingest)

    class DeletedSession(FakeSession):
        """抢锁成功（job 有值），但复查状态时行已不存在（scalar 返回 None）。"""

        async def execute(self, statement, params=None):
            sql = str(statement)
            self.statements.append(sql)
            self.params.append(params or {})

            class _Result:
                rowcount = 1

                def __init__(self, job):
                    self._job = job

                def mappings(self):
                    outer = self

                    class _M:
                        def first(self_inner):
                            return outer._job

                    return _M()

                def scalar(self):
                    return None      # ← 行没了

            return _Result(self.job if "RETURNING" in sql else None)

    session = DeletedSession(job={"id": 42, "user_id": 1, "space_id": 7, "source_name": "a.md",
                                  "origin_filename": "a.md", "subject_id": None})
    env.monkeypatch.setattr(ds, "SessionLocal", lambda: session)

    await ds.process_document(42)

    assert called == [], "文档已被删除，不能再写库（否则会复活旧内容）"
    assert any("SELECT status" in s for s in session.statements), "缺少写库前的状态复查"
    assert path.is_file(), "放弃写入时不能删文件（可能是用户刚重传的新版本）"


async def test_delete_rejects_processing_document(env):
    """删 processing 的文档要明确拒绝，而不是删完让 worker 复活它。"""
    from deepfocus.core.exceptions import InvalidInput

    async def fake_get_document(db, user_id, doc_id):
        return SimpleNamespace(id=doc_id, status="processing", space_id=7, source_name="a.md")

    env.monkeypatch.setattr(ds, "get_document", fake_get_document)

    with pytest.raises(InvalidInput, match="正在入库"):
        await ds.delete_document(FakeSession(), 1, 42)


async def test_retry_rejects_when_original_file_gone(env, tmp_path):
    """回归（2026-12-09 真机点出来的）：原文件没了就别让人点"重试"。

    入库成功后原文件会被删除；这种行如果因为别的原因变成 failed，
    点重试只会再失败一次（"原文件已被清理"）。现在直接提示"重新上传"。
    """
    from deepfocus.core.exceptions import InvalidInput

    gone = tmp_path / "gone-forever.md"      # 故意不创建

    async def fake_get_document(db, user_id, doc_id):
        return SimpleNamespace(id=doc_id, status="failed", space_id=7, source_name="gone-forever.md")

    env.monkeypatch.setattr(ds, "get_document", fake_get_document)
    env.monkeypatch.setattr(ds, "_upload_path", lambda sid, name: gone)

    with pytest.raises(InvalidInput, match="重新上传"):
        await ds.retry_document(FakeSession(), 1, 42)


# ---------------------------------------------------------------- 重试


async def test_retry_only_for_failed(env):
    from deepfocus.core.exceptions import InvalidInput

    async def fake_get_document(db, user_id, doc_id):
        return SimpleNamespace(id=doc_id, status="done")

    env.monkeypatch.setattr(ds, "get_document", fake_get_document)
    with pytest.raises(InvalidInput):
        await ds.retry_document(FakeSession(), 1, 42)


async def test_retry_requeues_failed(env, tmp_path):
    src = tmp_path / "a.md"
    src.write_bytes(b"# x")           # 原文件还在，重试才有意义

    async def fake_get_document(db, user_id, doc_id):
        return SimpleNamespace(id=doc_id, status="failed", space_id=7, source_name="a.md")

    env.monkeypatch.setattr(ds, "get_document", fake_get_document)
    env.monkeypatch.setattr(ds, "_upload_path", lambda sid, name: src)
    session = FakeSession()

    doc = await ds.retry_document(session, 1, 42)

    assert doc.status == "failed"          # 假 session 不真的改行；这里断言"发起了重排"
    assert env.submitted == [42]
    assert any("status = :pending" in s for s in session.statements)