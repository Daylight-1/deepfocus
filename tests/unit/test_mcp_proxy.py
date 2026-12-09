"""MCP spec → LangChain proxy tool：MCP-only 工具也要能进 ToolNode。"""

import pytest

from deepfocus.services.agent.toolbox.mcp import (
    MCP_LOCAL_ALLOWLIST,
    McpToolBox,
    ToolSpec,
    build_mcp_proxy_tools,
)


def test_build_proxy_tools_from_mcp_specs():
    spec = ToolSpec(
        name="get_note_metadata",
        description="返回笔记元数据",
        args={"title": {"type": "string", "description": "标题"}},
        required=("title",),
    )
    tools = build_mcp_proxy_tools([spec])
    assert len(tools) == 1
    assert tools[0].name == "get_note_metadata"
    assert tools[0].description == "返回笔记元数据"
    assert "title" in tools[0].args


# ---------------------------------------------------------------- 写工具白名单（2026-12-09）


class _RecordingLocal:
    """本地工具箱替身：记录哪些写方法被调用过。"""

    def __init__(self):
        self.called: list[str] = []

    async def search_notes(self, query, top_k=6):
        self.called.append("search_notes")
        return {"status": "ok", "chunks": []}

    async def delete_note(self, title):
        self.called.append("delete_note")
        return {"status": "ok"}

    async def write_note(self, title, content):
        self.called.append("write_note")
        return {"status": "ok"}


def _box(local):
    return McpToolBox(local, user_id=1, space_id=1, url="http://127.0.0.1:9/mcp", timeout_seconds=0.1, fallback=True)


@pytest.mark.asyncio
async def test_read_tool_may_proxy_to_local():
    local = _RecordingLocal()
    out = await _box(local).call_tool("search_notes", {"query": "x"})
    assert out.get("status") == "ok"
    assert local.called == ["search_notes"], "只读工具应能回退到本地实现"


@pytest.mark.asyncio
async def test_write_tool_is_blocked_not_proxied():
    """MCP 目录里出现本地写工具同名项时，必须拒绝，不能绕过确认卡。"""
    local = _RecordingLocal()
    out = await _box(local).call_tool("delete_note", {"title": "x"})

    assert out["status"] == "denied"
    assert out["error"]["code"] == "MCP_TOOL_BLOCKED"
    assert local.called == [], "写方法绝对不能被执行"


def test_allowlist_has_no_side_effect_tools():
    """白名单本身也要守住：以后有人往这里加写方法，测试会先红。"""
    assert not (MCP_LOCAL_ALLOWLIST & {"write_note", "delete_note", "save_plan", "delete_plan",
                                       "create_questions", "remember_global", "remember_space"})