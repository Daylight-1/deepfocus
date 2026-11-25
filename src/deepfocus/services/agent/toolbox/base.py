"""工具盒子的公共底座：三态 helper、预算常量、留痕。

所有分类服务（`notes` / `study` / `plan`）都继承 `BaseTools`，所以：
    ① 三态返回只有一个实现（`_ok` / `_empty` / `_degraded` / `_denied`）
    ② 留痕只有一个实现（`trace_tool_call`），写哪个 session 由调用方注入
    ③ 每请求构造一次，持有 `db` / `user_id` / `telemetry`
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeAlias

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import DomainError

logger = logging.getLogger(__name__)

# 留痕回调：接一条结构化 payload，自己决定写哪张表、用哪个 session
TelemetryWriter: TypeAlias = Callable[[dict[str, Any]], Awaitable[None]]

# ---- 上下文预算（docs/AGENT.md §3.0：单次工具返回别超过 ~6KB）----
STATS_BY_DATE_DAYS = 14        # 按日明细只给最近 14 天，更长的历史压缩成 by_subject
CHUNK_CONTENT_MAX_CHARS = 800  # 单条片段截断：6 条全文就能吃掉半个预算
FETCH_MAX_CHUNKS = 4           # 一次最多展开几块


def _ok(**payload: Any) -> dict:
    return {"status": "ok", **payload}


def _empty(**payload: Any) -> dict:
    return {"status": "empty", **payload}


def _degraded(exc: DomainError) -> dict:
    """查不动了（上游/库的问题）—— 让模型说"暂时查不了"，而不是"你没学过"。"""
    return {"status": "degraded", "error": {"code": exc.code, "message": str(exc)[:200]}}


def _denied(exc: DomainError) -> dict:
    """参数/权限不合法 —— 重试同一参数没意义，换个参数或放弃。"""
    return {"status": "denied", "error": {"code": exc.code, "message": str(exc)[:200]}}


def _clip(text: str, limit: int = CHUNK_CONTENT_MAX_CHARS) -> tuple[str, bool]:
    """截断，并告诉调用方"截过没有"——模型需要知道片段是不完整的。"""
    text = text or ""
    if len(text) <= limit:
        return text, False
    return text[:limit], True


async def trace_tool_call(
    telemetry: TelemetryWriter | None,
    tool: str,
    args: dict,
    result: dict,
    started: float,
) -> None:
    """把一次工具调用交给 telemetry 回调（所有分类共用）。

    只存"字数 + 预览"而不存整个返回：检索结果里是笔记正文，全存下来
    `df_trace` 会变成第二个语料库。要复现细节，靠 `args` 回去查。

    回调失败只留日志：这次调用本身成功了，不能因为记账失败丢结果。
    """
    if telemetry is None:
        return
    payload = {
        "tool": tool,
        "args": args,
        "status": result.get("status"),
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "result_chars": len(json.dumps(result, ensure_ascii=False, default=str)),
        "error": result.get("error"),
        "truncated": bool(result.get("truncated")),
    }
    try:
        await telemetry(payload)
    except Exception:  # noqa: BLE001
        logger.warning("写 tool trace 失败 tool=%s", tool, exc_info=True)


class BaseTools:
    """分类工具的基类：持有请求级依赖，提供 `_trace` 与「引用编号」。"""

    def __init__(
        self,
        db: AsyncSession,
        user_id: int,
        telemetry: TelemetryWriter | None = None,
    ) -> None:
        self._db = db
        self._user_id = user_id
        self._telemetry = telemetry
        # ⭐ 本轮引用编号（2026-11-26）：模型要在正文里写 [n] 角标，就必须先有编号可抄。
        # 旧路径是代码把 `[i] 《文件》` 拼进 prompt，所以模型自然会写 [i]；
        # agent 模式下工具返回 JSON，没有编号，模型只能写"文件名+章节"，前端角标全失效。
        # 这里在 toolbox 上维护一个请求内自增计数：同一轮里 search/fetch 拿到的块编号连续且不重复。
        # 并发安全：ToolNode 会用 gather 同时跑多个工具，必须加锁，否则两批块会抢到同一个号。
        self._cite = 0
        self._cite_lock = asyncio.Lock()

    async def _alloc_cites(self, count: int) -> list[int]:
        """一次分配 `count` 个连续编号（1-based）。"""
        if count <= 0:
            return []
        async with self._cite_lock:
            start = self._cite + 1
            self._cite += count
            return list(range(start, self._cite + 1))

    def reset_cites(self) -> None:
        """每轮开始时清零（由 `dispatch` 调）——上一轮的 [3] 不能和这一轮的 [3] 撞。"""
        self._cite = 0

    async def _trace(self, tool: str, args: dict, result: dict, started: float) -> None:
        await trace_tool_call(self._telemetry, tool, args, result, started)