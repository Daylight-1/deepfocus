"""2026-12-09 外部审查提出、已修复的三条回归测试。

三条都属"看起来正常、实际少了一半"的类型，所以用最小 state 直接钉节点行为：
  1. `after_tools`：撞预算闸的那一轮如果出了题，**卡片仍要推**（原来只在闸前推 sources）；
  2. `fallback`：已经流式写过正文时，兜底话术要**主动推**（原来只塞进 messages，用户看不到）；
  3. `quiz_followup_stream`：讲评抛错要变成 `error` 事件（原来 SSE 静默断流）。
"""

import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from deepfocus.agent.nodes.after_tools import after_tools, saved_plan_id
from deepfocus.agent.nodes.fallback import fallback
from deepfocus.services import conversation_service as cs


def _quiz_tool_message() -> ToolMessage:
    return ToolMessage(
        content=json.dumps({"status": "ok", "items": [{"id": 7, "stem": "题干"}]}, ensure_ascii=False),
        tool_call_id="call-1",
        name="create_questions",
    )


def test_after_tools_pushes_quiz_even_when_budget_exhausted():
    """预算闸与出题卡片互不影响：题已经落库了，就必须让用户看见卡片。"""
    state = {
        "messages": [
            HumanMessage(content="出 2 道题"),
            AIMessage(content="", tool_calls=[{"name": "create_questions", "args": {}, "id": "call-1"}]),
            _quiz_tool_message(),
        ],
        "tool_rounds": 0,
        "cited_chunks": [],
        "task_steps": [],
        "remaining_steps": 2,          # ← 安全闸会立刻触发
    }
    events: list[dict] = []

    cmd = after_tools(state, SimpleNamespace(stream_writer=events.append))

    assert cmd.goto == "fallback"
    assert any(e.get("type") == "quiz" for e in events), f"预算闸吞掉了出题卡片：{events}"
    assert cmd.update.get("quiz_pushed") is True


def test_fallback_streams_its_text_to_frontend():
    """兜底话术要出现在正文里（否则用户只看到任务卡变红）。"""
    events: list[dict] = []

    cmd = fallback(
        {"accept_failures": ["计划天数不对"], "supervisor_failures": []},
        SimpleNamespace(stream_writer=events.append),
    )

    assert cmd.goto == "__end__"
    pushed = [e for e in events if e.get("type") == "fallback_text"]
    assert pushed, f"没有推送兜底文案：{events}"
    assert "没有通过验收" in pushed[0]["text"]


def test_fallback_without_stream_writer_still_returns_message():
    """没有 stream_writer（单测/旧调用）时不能炸，仍然要补一条 AI 消息。"""
    cmd = fallback({}, SimpleNamespace())
    assert isinstance(cmd.update["messages"][0], AIMessage)


@pytest.mark.asyncio
async def test_quiz_followup_error_surfaces_as_event(monkeypatch):
    """讲评失败必须变成 error 事件，而不是让 SSE 静默结束。"""

    async def boom(*args, **kwargs):
        raise RuntimeError("db down")
        yield  # pragma: no cover

    monkeypatch.setattr(cs, "_quiz_followup_impl", boom)
    events = [(kind, data) async for kind, data in cs.quiz_followup_stream(1, 1, [])]

    assert events and events[-1][0] == "error", f"应该以 error 收尾：{events}"
    assert "讲评失败" in events[-1][1]["message"]
    assert events[-1][1]["code"] == "RuntimeError"


# ---------------------------------------------------------------- #9 验收对象


def test_saved_plan_id_reads_tool_result():
    """`after_tools` 从 save_plan 的结果里取 plan_id 给验收用。"""
    ok = ToolMessage(
        content=json.dumps({"status": "ok", "plan_id": 42}, ensure_ascii=False),
        tool_call_id="c1", name="save_plan",
    )
    denied = ToolMessage(
        content=json.dumps({"status": "denied", "plan_id": 7}, ensure_ascii=False),
        tool_call_id="c2", name="save_plan",
    )
    other = ToolMessage(content=json.dumps({"status": "ok"}), tool_call_id="c3", name="list_plans")
    bad = ToolMessage(content="not json", tool_call_id="c4", name="save_plan")

    assert saved_plan_id([ok]) == 42
    assert saved_plan_id([denied]) == 0, "被拒的保存不能当成已保存"
    assert saved_plan_id([other, bad]) == 0
    assert saved_plan_id([]) == 0