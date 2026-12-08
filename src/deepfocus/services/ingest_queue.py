"""入库队列（2026-12-08）：进程内 asyncio 队列 + 固定几个 worker。

为什么不上 Celery / RQ / Redis：
    单机自用，上传频率是"一天几篇"。引入中间件的代价（部署、监控、序列化协议）
    远大于它带来的收益；真正的可靠性需求（重启不丢任务）用 DB 里的状态 + 启动扫描就够了。

三条硬约束（都在下面代码里体现）：
    1. **先 commit 再入队**：不 commit 的话 worker 拿到 id 去查是空的，任务静默丢失；
    2. **worker 自己开 session**：请求的 session 在响应返回时就关了，复用会炸；
    3. **worker 不能死**：单条任务抛异常只记日志，循环继续（否则第一个坏文件就让整条队列停摆）。

进度不落库：放在进程内字典 `_PROGRESS` 里，`GET /documents` 时合并进响应。
代价是重启后归零（那时任务本来也重新排队了）；换来的是**一个迁移都不用加**。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import text

from deepfocus.core.db import SessionLocal
from deepfocus.services.ingest_states import PENDING, PROCESSING

logger = logging.getLogger(__name__)

WORKERS = 2          # embedding 是网络 IO，2 个并发够用又不至于打满额度
_queue: asyncio.Queue[int] = asyncio.Queue()
_tasks: list[asyncio.Task] = []
_PROGRESS: dict[int, dict[str, Any]] = {}


# ---------------------------------------------------------------- 进度（进程内）


def set_progress(document_id: int, **fields: Any) -> None:
    """更新某篇文档的进度。字段自由：`stage` / `chunks` / `done` / `bytes`。"""
    current = _PROGRESS.setdefault(document_id, {})
    current.update(fields)


def progress_of(document_id: int) -> dict[str, Any] | None:
    value = _PROGRESS.get(document_id)
    return dict(value) if value else None


def clear_progress(document_id: int) -> None:
    _PROGRESS.pop(document_id, None)


# ---------------------------------------------------------------- 队列


async def submit(document_id: int) -> None:
    await _queue.put(document_id)


def queue_size() -> int:
    return _queue.qsize()


async def worker(index: int) -> None:
    """常驻 worker：取一个 id → 处理 → 无论成败都回到取下一个。"""
    from deepfocus.services.document_service import process_document  # 延迟导入，避免环

    logger.info("ingest worker %d 启动", index)
    while True:
        document_id = await _queue.get()
        try:
            await process_document(document_id)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 —— 单个任务失败不能拖垮整条队列
            logger.exception("处理文档失败 doc=%s（worker %d 继续）", document_id, index)
        finally:
            _queue.task_done()


async def start(workers: int = WORKERS) -> None:
    """应用启动时调用（lifespan）。"""
    global _tasks
    if _tasks:
        return
    _tasks = [asyncio.create_task(worker(i), name=f"ingest-{i}") for i in range(workers)]


async def stop() -> None:
    for task in _tasks:
        task.cancel()
    for task in _tasks:
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    _tasks.clear()


async def recover() -> int:
    """启动时把"上次没跑完"的任务捡回来。

    两件事：① `processing` 的置回 `pending`（进程崩在半路，没有任何人在处理它了）；
    ② 所有 `pending` 重新入队。返回重新排队的条数，方便在启动日志里看到。
    """
    async with SessionLocal() as db:
        reset = await db.execute(
            text(
                "UPDATE df_document SET status = :pending, updated_at = now() "
                "WHERE status = :processing"
            ),
            {"pending": PENDING, "processing": PROCESSING},
        )
        ids = (
            await db.execute(
                text("SELECT id FROM df_document WHERE status = :pending ORDER BY id"),
                {"pending": PENDING},
            )
        ).scalars().all()
        await db.commit()

    for document_id in ids:
        await submit(int(document_id))
    logger.info("入库恢复：%d 篇重新排队（其中 %d 篇从 processing 重置）", len(ids), reset.rowcount or 0)
    return len(ids)