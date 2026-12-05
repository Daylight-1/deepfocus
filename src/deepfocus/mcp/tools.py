"""DeepFocus MCP 只读服务的工具集合。

只暴露读工具；写工具必须在生产 ToolBox 里走确认卡，不放进 MCP。
"""

from __future__ import annotations

from deepfocus.core.db import SessionLocal
from deepfocus.mcp.auth import require_scope
from deepfocus.services.agent.toolbox import ToolBox


def _box(scope: str) -> ToolBox:
    ctx = require_scope(scope)
    return ToolBox(
        SessionLocal,
        ctx.user_id,
        space_id=ctx.space_id,
        read_only=True,
    )


async def search_notes(query: str, top_k: int = 6) -> dict:
    """在当前空间检索笔记（只读）。"""
    return await _box("notes:read").search_notes(query=query, top_k=top_k)


async def read_note(title: str, max_chars: int = 6000) -> dict:
    """读取当前空间的一篇笔记全文（只读）。"""
    return await _box("notes:read").read_note(title=title, max_chars=max_chars)


async def list_plans(limit: int = 5) -> dict:
    """查看当前空间最近的计划（只读）。"""
    return await _box("plans:read").list_plans(limit=limit)


async def get_study_stats(days: int = 28) -> dict:
    """查看最近打卡聚合统计（只读）。"""
    return await _box("stats:read").get_study_stats(days=days)


async def get_note_metadata(title: str) -> dict:
    """按标题返回笔记元数据（标题、分块数、字数，只读）。"""
    box = _box("notes:read")
    meta = await box.note_meta(title)
    if not meta.get("exists"):
        return {"status": "empty", "hint": f"没有《{title}》"}
    return {
        "status": "ok",
        "title": str(meta.get("source_name") or title).removesuffix(".md"),
        "chunks": meta.get("chunks"),
        "chars": meta.get("chars"),
    }


__all__ = ["get_note_metadata", "get_study_stats", "list_plans", "read_note", "search_notes"]