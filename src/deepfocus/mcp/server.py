"""DeepFocus MCP Server（只读）。

启动：
    uv run python -m deepfocus.mcp.server

它只暴露 4 个读工具；写工具不在这里，避免绕过确认卡。
"""

from __future__ import annotations

import os

import uvicorn
from mcp.server.fastmcp import FastMCP

from deepfocus.mcp.auth import MCPAuthMiddleware
from deepfocus.mcp.tools import get_note_metadata as _get_note_metadata
from deepfocus.mcp.tools import get_study_stats as _get_study_stats
from deepfocus.mcp.tools import list_plans as _list_plans
from deepfocus.mcp.tools import read_note as _read_note
from deepfocus.mcp.tools import search_notes as _search_notes

MCP_HOST = os.getenv("MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("MCP_PORT", "8765"))

mcp = FastMCP(
    "deepfocus-readonly",
    host=MCP_HOST,
    port=MCP_PORT,
    streamable_http_path="/mcp",
)


@mcp.tool()
async def search_notes(query: str, top_k: int = 6) -> dict:
    """在当前空间检索笔记（只读）。"""
    return await _search_notes(query=query, top_k=top_k)


@mcp.tool()
async def read_note(title: str, max_chars: int = 6000) -> dict:
    """读取当前空间的一篇笔记全文（只读）。"""
    return await _read_note(title=title, max_chars=max_chars)


@mcp.tool()
async def list_plans(limit: int = 5) -> dict:
    """查看当前空间最近的计划（只读）。"""
    return await _list_plans(limit=limit)


@mcp.tool()
async def get_study_stats(days: int = 28) -> dict:
    """查看最近打卡聚合统计（只读）。"""
    return await _get_study_stats(days=days)


@mcp.tool()
async def get_note_metadata(title: str) -> dict:
    """按标题返回笔记元数据（标题、分块数、更新时间，只读）。"""
    return await _get_note_metadata(title=title)


def build_app():
    app = mcp.streamable_http_app()
    app.add_middleware(MCPAuthMiddleware)
    return app


def main() -> None:
    uvicorn.run(build_app(), host=MCP_HOST, port=MCP_PORT)


if __name__ == "__main__":
    main()