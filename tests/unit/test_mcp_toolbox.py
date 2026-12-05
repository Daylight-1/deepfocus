"""McpToolBox：MCP 成功走代理，失败回退本地/降级。"""

import pytest

from deepfocus.services.agent.toolbox.mcp import McpToolBox


class Local:
    async def search_notes(self, query, top_k=6):
        return {"status": "ok", "from": "local", "query": query}

    async def read_note(self, title, max_chars=6000):
        return {"status": "ok", "from": "local", "title": title}

    async def list_plans(self, limit=5):
        return {"status": "ok", "from": "local", "limit": limit}

    async def get_study_stats(self, days=28):
        return {"status": "ok", "from": "local", "days": days}


@pytest.mark.asyncio
async def test_mcp_success_uses_server_result(monkeypatch):
    box = McpToolBox(Local(), user_id=1, space_id=9, url="http://mcp", fallback=True)

    async def fake_call(tool, arguments):
        return {"status": "ok", "from": "mcp", "tool": tool}

    monkeypatch.setattr(box, "_call", fake_call)
    result = await box.search_notes("checkpointer")
    assert result["from"] == "mcp"
    assert result["tool"] == "search_notes"


@pytest.mark.asyncio
async def test_mcp_failure_falls_back_to_local(monkeypatch):
    box = McpToolBox(Local(), user_id=1, space_id=9, url="http://mcp", fallback=True)

    async def fake_call(tool, arguments):
        raise RuntimeError("mcp down")

    monkeypatch.setattr(box, "_call", fake_call)
    result = await box.read_note("A")
    assert result["from"] == "local"
    assert result["title"] == "A"


@pytest.mark.asyncio
async def test_mcp_failure_without_fallback_is_degraded(monkeypatch):
    box = McpToolBox(Local(), user_id=1, space_id=9, url="http://mcp", fallback=False)

    async def fake_call(tool, arguments):
        raise RuntimeError("mcp down")

    monkeypatch.setattr(box, "_call", fake_call)
    result = await box.list_plans()
    assert result["status"] == "degraded"
    assert result["error"]["code"] == "MCP_UNAVAILABLE"


@pytest.mark.asyncio
async def test_unproxied_write_method_delegates_to_local():
    box = McpToolBox(Local(), user_id=1, space_id=9, url="http://mcp")
    # Local 没有 save_plan 时，__getattr__ 抛 AttributeError 是预期边界
    with pytest.raises(AttributeError):
        box.save_plan("2026-12-05", [])