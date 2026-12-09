import asyncio
import hashlib
import logging
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import SessionLocal
from deepfocus.core.exceptions import (
    DocumentNotFound,
    FileTooLarge,
    InvalidInput,
    ParseFailed,
    UnsupportedFormat,
)
from deepfocus.models import Document
from deepfocus.repositories import document_chunk_repo, document_repo
from deepfocus.services import ingest_queue
from deepfocus.services.ingest_states import DONE, FAILED, PENDING, PROCESSING, is_open
from deepfocus.services.rag import SUPPORTED_SUFFIXES, ingest_text, parse_file
from deepfocus.services.space_service import ensure_default_space

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 和 docs/API.md §4.11 保持一致

# 上传的原文件先落这里，等后台任务处理完再删（2026-12-08 起异步化，不能再放临时目录：
# 请求结束就没人管它了，而处理可能在几十秒之后才开始）
BASE_DIR = Path(__file__).resolve().parents[3]
UPLOAD_DIR = BASE_DIR / "uploads"


def _upload_path(space_id: int, source_name: str) -> Path:
    """原文件的落地路径：**由 (空间, 文件名) 决定，可重算**。

    为什么要可重算：服务重启后要从 `pending` 的文档行反推"它的文件在哪"。
    用 uuid 命名就拿不回来了；用 hash 命名则同空间同名文件天然共用一份（重传即覆盖）。
    """
    suffix = Path(source_name).suffix.lower()
    digest = hashlib.sha256(source_name.encode("utf-8")).hexdigest()[:16]
    return UPLOAD_DIR / f"{space_id}_{digest}{suffix}"


def _document_out(doc: Document) -> dict:
    """文档行 → 接口形状（补上不落库的 `progress`）。"""
    return {
        "id": doc.id,
        "source_name": doc.source_name,
        "chunk_count": doc.chunk_count,
        "token_count": doc.token_count,
        "updated_at": doc.updated_at,
        "subject_id": doc.subject_id,
        "status": doc.status,
        "error_message": doc.error_message,
        "progress": ingest_queue.progress_of(doc.id),
        # 上传回执：例如"同名文件正在入库，本次未生效"（不落库，只在这次响应里带）
        "notice": getattr(doc, "upload_notice", None),
    }


async def list_documents(db: AsyncSession, user_id: int, space_id: int | None = None):
    docs = await document_repo.list_by_user(db, user_id, space_id=space_id)
    return {
        "documents": [_document_out(doc) for doc in docs],
        "summary": {
            "documents": len(docs),
            "chunks": sum(doc.chunk_count for doc in docs),
            "tokens": sum(doc.token_count for doc in docs),
        },
    }


async def accept_upload(
    db: AsyncSession,
    user_id: int,
    filename: str,
    content: bytes,
    space_id: int | None = None,
    subject_id: int | None = None,
) -> Document:
    """**只收下**：校验 → 落盘 → 建 `pending` 行 → 入队，立刻返回。

    真正耗时的解析/切分/向量化在 `process_document` 里跑（后台 worker）。

    幂等：同空间同名文件如果已经在排队/处理中，直接复用那一行（不再起第二个任务，
    否则同一篇资料会被两个 worker 同时 embedding，既费钱又可能写乱 chunk）。
    """
    if len(content) > MAX_UPLOAD_BYTES:
        raise FileTooLarge(f"文件超过 {MAX_UPLOAD_BYTES // 1024 // 1024} MB")

    filename = Path(filename or "").name
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise UnsupportedFormat(f"不支持的格式：{suffix or '（无扩展名）'}")

    if space_id is None:
        space_id = (await ensure_default_space(db, user_id)).id

    existing = await document_repo.get_by_source(db, user_id, space_id, filename)
    if existing is not None and is_open(existing.status):
        # ⚠️ 2026-12-09：这里**不覆盖磁盘文件**（正在跑的 worker 可能已经读了一半），
        # 所以这次上传的内容不会生效。必须明确回执 —— 之前静默 return，
        # 用户以为"重传替换成功了"，实际入库的还是第一次那份。
        existing.__dict__["upload_notice"] = (
            "同名文件正在入库，本次上传的内容未生效；等它处理完再传会覆盖这一份。"
        )
        return existing

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = _upload_path(space_id, filename)
    await asyncio.to_thread(path.write_bytes, content)   # 20 MB 落盘别占事件循环

    await document_repo.upsert(
        db,
        user_id=user_id,
        space_id=space_id,
        source_name=filename,
        origin_filename=filename,
        status=PENDING,
        error_message=None,
        chunk_count=0,
        token_count=0,
        subject_id=subject_id,
    )
    doc = await document_repo.get_by_source(db, user_id, space_id, filename)
    if doc is None:  # pragma: no cover —— upsert 刚执行过
        raise DocumentNotFound("入队后查不到文档")
    await db.commit()          # ⚠️ 必须先提交：worker 拿到 id 去查，查不到就等于把任务丢了
    await ingest_queue.submit(doc.id)
    await db.refresh(doc)
    return doc


async def process_document(document_id: int) -> None:
    """后台处理一篇：抢锁 → 解析 → 切分 → 向量化 → 写库。

    抢锁那一步（`WHERE status='pending'`）就是状态机的落地：
    重复入队、或者重启后两个 worker 抢同一行时，只有一条 UPDATE 会返回行。
    """
    async with SessionLocal() as db:
        row = await db.execute(
            text(
                "UPDATE df_document SET status = :processing, error_message = NULL, updated_at = now() "
                "WHERE id = :id AND status = :pending "
                "RETURNING id, user_id, space_id, source_name, origin_filename, subject_id"
            ),
            {"processing": PROCESSING, "pending": PENDING, "id": document_id},
        )
        job = row.mappings().first()
        await db.commit()
    if job is None:
        return          # 已经有人在处理它（或状态不允许）——不重复干活

    doc_id = int(job["id"])
    path = _upload_path(int(job["space_id"]), job["source_name"])
    succeeded = False
    try:
        ingest_queue.set_progress(doc_id, stage="parsing", chunks=0, done=0)
        if not path.is_file():
            raise ParseFailed("原文件已被清理，请重新上传")

        # markitdown 是同步阻塞调用：放线程里跑，别卡住整个事件循环（会拖慢所有请求）
        text_content = await asyncio.to_thread(parse_file, path)
        if not text_content.strip():
            raise ParseFailed("解析不出文字，可能是扫描版 PDF")

        # ⭐ 2026-12-09：解析/向量化要几十秒，这期间用户可能已经删掉这篇（或在处理中重传了同名文件）。
        # 不复查就会：`ingest_text` 按 source_name 把**已删的行复活**（新 id、旧内容），
        # 或者把旧内容写进用户刚重传的新行，最后还把新文件 unlink 掉。
        # 复查放在**写库之前**、用独立事务读，不占住后面的写入事务。
        async with SessionLocal() as db:
            status_now = (
                await db.execute(
                    text("SELECT status FROM df_document WHERE id = :id"), {"id": doc_id}
                )
            ).scalar()
        if status_now != PROCESSING:
            logger.info(
                "文档已被删除或状态已变（%s），放弃写入 doc=%s", status_now, doc_id
            )
            return          # 不写 chunk、不删文件（文件可能属于用户刚传的新版本）

        ingest_queue.set_progress(doc_id, stage="embedding")
        async with SessionLocal() as db:
            # ingest_text 内部会把 df_document 写成 status=done（写 chunks 的同一个事务里），
            # 所以这里不再单独 UPDATE 一次状态 —— 状态只留这一个写入口
            await ingest_text(
                db,
                int(job["user_id"]),
                int(job["space_id"]),
                job["source_name"],
                text_content,
                origin_filename=job["origin_filename"],
                subject_id=job["subject_id"],
                on_progress=lambda done, total: ingest_queue.set_progress(
                    doc_id, stage="embedding", done=done, chunks=total
                ),
            )
            await db.commit()

        ingest_queue.set_progress(doc_id, stage="done")
        logger.info("入库完成 doc=%s source=%s", doc_id, job["source_name"])
        succeeded = True
    except Exception as exc:  # noqa: BLE001 —— 任何失败都要落到 failed + 原因
        succeeded = False
        message = f"{type(exc).__name__}: {exc}"[:300]
        logger.warning("入库失败 doc=%s: %s", doc_id, message, exc_info=True)
        async with SessionLocal() as db:       # 单独事务：处理事务已经回滚了
            await db.execute(
                text(
                    "UPDATE df_document SET status = :failed, error_message = :message, "
                    "updated_at = now() WHERE id = :id"
                ),
                {"failed": FAILED, "message": message, "id": doc_id},
            )
            await db.commit()
    finally:
        ingest_queue.clear_progress(doc_id)
        # ⭐ 成功才删原文件；**失败要留着** —— 否则"重试"永远只会得到
        # "原文件已被清理，请重新上传"，那个按钮就是摆设（2026-12-08 验收时发现的）。
        # 失败文件在用户点重试成功后删除，或在删除这篇资料时删除。
        if succeeded:
            path.unlink(missing_ok=True)


async def retry_document(db: AsyncSession, user_id: int, document_id: int) -> Document:
    """把一份 `failed` 的资料重新排队。"""
    doc = await get_document(db, user_id, document_id)
    if doc.status != FAILED:
        raise InvalidInput(f"只有处理失败的资料可以重试（当前：{doc.status}）")
    # ⚠️ 2026-12-09（真机点出来的）：原文件可能在"入库成功后被删"或"被手工清理"，
    # 这种情况下重试**必然**失败（worker 只会再报一次"原文件已被清理"），
    # 直接把话说明白，让用户重新上传，而不是让他点一次、等几秒、再看到同一条错误。
    if not _upload_path(int(doc.space_id), doc.source_name).is_file():
        raise InvalidInput("这份资料的原文件已不在（入库成功后会删除），请重新上传，而不是重试")
    result = await db.execute(
        text(
            "UPDATE df_document SET status = :pending, error_message = NULL, updated_at = now() "
            "WHERE id = :id AND user_id = :uid AND status = :failed"
        ),
        {"pending": PENDING, "failed": FAILED, "id": document_id, "uid": user_id},
    )
    if result.rowcount == 0:
        raise InvalidInput("状态已变化，请刷新后再试")
    await db.commit()
    await ingest_queue.submit(document_id)
    await db.refresh(doc)
    return doc


async def create_note(
    db: AsyncSession,
    user_id: int,
    space_id: int,
    title: str,
    content: str,
    subject_id: int | None = None,
) -> Document:
    """用户手写一篇笔记 → 走和上传同一条链路（切分 + 向量化 + 落库）。

    `source_name` 用「标题.md」：同标题再写一次就是**覆盖**那篇（幂等），
    用户心智是"我改的是这篇笔记"，不是"又多了第 10 版"。
    """
    title = (title or "").strip()
    if not title:
        raise ParseFailed("标题不能为空")
    if not (content or "").strip():
        raise ParseFailed("笔记内容不能为空")

    source_name = f"{title[:200]}.md"
    doc, _ = await ingest_text(
        db, user_id, space_id, source_name, content, origin_filename=source_name, subject_id=subject_id
    )
    await db.commit()
    return doc


async def update_note_content(
    db: AsyncSession, user_id: int, doc_id: int, content: str
):
    """改一篇笔记的正文：重新切分 + 向量化（复用 ingest_text，按 source_name 覆盖）。

    为什么不能只 UPDATE raw_text：检索走的是 `df_document_chunk` 的 embedding，
    不重跑切分的话，改了正文但搜到的还是旧内容。
    """
    doc = await get_document(db, user_id, doc_id)
    if not (content or "").strip():
        raise ParseFailed("正文不能为空")
    if doc.status == "failed":
        # 解析失败的文档（比如扫描件）允许用户直接补正文
        pass
    await ingest_text(
        db,
        user_id,
        doc.space_id,
        doc.source_name,
        content,
        origin_filename=doc.origin_filename,
        subject_id=doc.subject_id,
    )
    await db.commit()
    refreshed = await document_repo.get_by_source(db, user_id, doc.space_id, doc.source_name)
    return refreshed or doc


async def get_document(db: AsyncSession, user_id: int, id: int):
    doc=await document_repo.get_by_id_and_user(db, id, user_id)
    if not doc:
        raise DocumentNotFound("文档不存在")
    return doc


async def delete_document(db: AsyncSession,user_id: int,id:int):
    doc=await get_document(db,user_id,id)
    # 2026-12-09：正在入库的行不允许删 —— worker 已经拿到它的 source_name 和文件路径，
    # 删了它还会继续写，结果就是"删掉的资料又出现在列表里"（upsert 按 source_name 复活）。
    # 想删就等它处理完（几秒），或者先看失败原因再重试。
    if is_open(doc.status):
        raise InvalidInput("这篇资料正在入库，等它处理完再删（或等失败后重试）")
    await document_chunk_repo.delete_by_source(db,user_id,doc.space_id,doc.source_name)
    await document_repo.delete_by_source(db,user_id,doc.space_id,doc.source_name)
    await db.commit()
    # 异步入库后原文件由我们管（失败时会留着供重试）：删资料时一起清掉，避免残留
    _upload_path(doc.space_id, doc.source_name).unlink(missing_ok=True)
    return None


