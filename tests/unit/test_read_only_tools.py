"""只读模式：写工具必须在入口拒绝，不能碰 DB。

2026-12-03 加：personal 评测在真实空间跑，必须保证模型即使调用 remember_* /
write_note / save_plan，也写不进去；这里用 session_factory=None 证明没走到 DB。
"""

import pytest
from deepfocus.services.agent.toolbox import ToolBox
from deepfocus.services.conversation_service import _agent_ctx


def _box() -> ToolBox:
    return ToolBox(
        session_factory=None,  # 只要走到 DB 就会炸，证明入口已返回
        user_id=1,
        space_id=1,
        read_only=True,
    )


@pytest.mark.asyncio
async def test_write_note_is_denied_in_read_only():
    result = await _box().write_note("标题", "正文")
    assert result["status"] == "denied"
    assert result["error"]["code"] == "READ_ONLY"


@pytest.mark.asyncio
async def test_delete_note_is_denied_in_read_only():
    result = await _box().delete_note("标题")
    assert result["status"] == "denied"
    assert result["error"]["code"] == "READ_ONLY"


@pytest.mark.asyncio
async def test_plan_writes_are_denied_in_read_only():
    box = _box()
    saved = await box.save_plan("2026-12-03", [{"date": "2026-12-03", "items": []}])
    deleted = await box.delete_plan(1)
    assert saved["error"]["code"] == "READ_ONLY"
    assert deleted["error"]["code"] == "READ_ONLY"


@pytest.mark.asyncio
async def test_memory_writes_are_denied_in_read_only():
    box = _box()
    space = await box.remember_space("一条结论")
    glob = await box.remember_global("一个偏好")
    assert space["error"]["code"] == "READ_ONLY"
    assert glob["error"]["code"] == "READ_ONLY"


@pytest.mark.asyncio
async def test_create_questions_is_denied_in_read_only():
    result = await _box().create_questions(count=1, topic="LangGraph")
    assert result["status"] == "denied"
    assert result["error"]["code"] == "READ_ONLY"


@pytest.mark.asyncio
async def test_agent_ctx_reads_eval_read_only_env(monkeypatch):
    monkeypatch.setenv("EVAL_READ_ONLY", "1")
    ctx = await _agent_ctx(user_id=1, space_id=1)
    assert ctx.read_only is True
    assert ctx.toolbox._read_only is True


@pytest.mark.asyncio
async def test_agent_ctx_defaults_to_writable(monkeypatch):
    monkeypatch.delenv("EVAL_READ_ONLY", raising=False)
    ctx = await _agent_ctx(user_id=1, space_id=1)
    assert ctx.read_only is False
    assert ctx.toolbox._read_only is False