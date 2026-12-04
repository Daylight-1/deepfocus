"""Supervisor 单测：重复调用、时长预算、工具签名。"""

from langchain_core.messages import AIMessage

from deepfocus.agent.supervisor import (
    append_signatures,
    budget_seconds,
    call_signatures,
    repeated_call,
    supervisor_reasons,
)
from deepfocus.agent.task import Budget, TaskSpec


def _ai(name: str, **args) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": "x", "type": "tool_call"}],
    )


def test_call_signatures_from_last_tool_call_ai_message():
    messages = [_ai("search_notes", query="x"), _ai("read_note", title="A")]
    sigs = call_signatures(messages)
    assert len(sigs) == 1
    assert sigs[0].startswith("read_note:")


def test_repeated_call_only_after_three_identical():
    assert not repeated_call(["a", "b", "a"])
    assert repeated_call(["a", "a", "a"])
    assert not repeated_call(["a", "a"])


def test_append_signatures_keeps_tail():
    existing = ["a"] * 30
    out = append_signatures(existing, [_ai("search_notes", query="x")])
    assert len(out) == 30
    assert out[-1].startswith("search_notes:")


def test_budget_seconds_uses_task_spec():
    spec = TaskSpec(
        objective="x",
        deliverables=[{"type": "answer"}],
        acceptance=[{"kind": "answer_nonempty"}],
        budget=Budget(max_tool_calls=3, max_seconds=30),
    )
    assert budget_seconds({"task_spec": spec.model_dump()}) == 30
    assert budget_seconds({}) == Budget().max_seconds


def test_supervisor_flags_repeat_and_timeout():
    spec = TaskSpec(
        objective="x",
        deliverables=[{"type": "answer"}],
        acceptance=[{"kind": "answer_nonempty"}],
        budget=Budget(max_seconds=10),
    )
    state = {
        "task_spec": spec.model_dump(),
        "tool_signatures": ["write_note:{}", "write_note:{}", "write_note:{}"],
        "task_started_at": 100.0,
    }
    reasons = supervisor_reasons(state, now=200.0)
    assert any("有副作用工具连续调用" in r for r in reasons)
    assert any("超过预算" in r for r in reasons)


def test_supervisor_ignores_repeated_read_only_tools():
    state = {
        "tool_signatures": ["read_note:{}", "read_note:{}", "read_note:{}"],
    }
    assert supervisor_reasons(state) == []