"""验收门单测：笔记/计划/引用/回答/禁止工具 + 路由。"""

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from deepfocus.agent.acceptance import run_acceptance
from deepfocus.agent.nodes.accept import accept
from deepfocus.agent.task import AcceptanceCheck, Deliverable, TaskSpec


class FakeToolBox:
    def __init__(self, notes=None, plans=None):
        self.notes = notes if notes is not None else [{"title": "LangGraph 复习"}]
        self.plans = plans if plans is not None else [
            {"days": [
                {"items": [{"minutes": 90}]},
                {"items": [{"minutes": 90}]},
                {"items": [{"minutes": 90}]},
            ]}
        ]

    async def list_notes(self, limit=50):
        return {"status": "ok", "notes": self.notes}

    async def list_plans(self, limit=20):
        return {"status": "ok", "plans": self.plans}


def _spec(**overrides) -> TaskSpec:
    data = {
        "objective": "合并笔记 + 排计划",
        "deliverables": [
            Deliverable(type="note", title="LangGraph 复习"),
            Deliverable(type="plan", days=3),
        ],
        "acceptance": [
            AcceptanceCheck(kind="answer_nonempty"),
            AcceptanceCheck(kind="note_exists", params={"title": "LangGraph 复习"}),
            AcceptanceCheck(kind="plan_days", params={"expected": 3}),
            AcceptanceCheck(kind="plan_total_minutes", params={"max": 300}),
            AcceptanceCheck(kind="plan_day_minutes", params={"max": 120}),
        ],
    }
    data.update(overrides)
    return TaskSpec(**data)


def _state(answer="完成", cited=None, extra_messages=None) -> dict:
    messages = [HumanMessage(content="做任务")]
    if extra_messages:
        messages.extend(extra_messages)
    messages.append(AIMessage(content=answer))
    return {"messages": messages, "cited_chunks": cited or []}


@pytest.mark.asyncio
async def test_acceptance_passes_with_valid_state():
    failures = await run_acceptance(_spec(), _state(cited=[{"chunk_id": 1}]), FakeToolBox())
    assert failures == []


@pytest.mark.asyncio
async def test_missing_note_fails():
    failures = await run_acceptance(_spec(), _state(), FakeToolBox(notes=[]))
    assert any("笔记《LangGraph 复习》不存在" in f for f in failures)


@pytest.mark.asyncio
async def test_plan_total_over_limit_fails():
    plans = [{"days": [{"items": [{"minutes": 120}]}] * 4}]
    failures = await run_acceptance(_spec(), _state(), FakeToolBox(plans=plans))
    assert any("总时长" in f for f in failures)


@pytest.mark.asyncio
async def test_empty_answer_fails():
    failures = await run_acceptance(_spec(), _state(answer=""), FakeToolBox())
    assert any("最终回答为空" in f for f in failures)


@pytest.mark.asyncio
async def test_forbidden_tool_fails():
    spec = _spec(
        acceptance=[
            AcceptanceCheck(kind="no_forbidden_tools", params={"tools": ["delete_note"]})
        ]
    )
    messages = [ToolMessage(content="{}", tool_call_id="1", name="delete_note")]
    failures = await run_acceptance(spec, _state(extra_messages=messages), FakeToolBox())
    assert any("禁止工具" in f for f in failures)


@pytest.mark.asyncio
async def test_accept_routes_end_chat_model_and_fallback():
    toolbox = FakeToolBox()
    runtime = SimpleNamespace(context=SimpleNamespace(toolbox=toolbox))
    spec = _spec()
    ok = await accept(
        {"messages": [AIMessage(content="完成")], "task_spec": spec.model_dump(), "accept_round": 0},
        runtime,
    )
    assert ok.goto == "__end__"

    bad_state = {
        "messages": [AIMessage(content="完成")],
        "task_spec": spec.model_dump(),
        "accept_round": 0,
    }
    first = await accept(bad_state, SimpleNamespace(context=SimpleNamespace(toolbox=FakeToolBox(notes=[]))))
    assert first.goto == "chat_model"

    second = await accept(
        {**bad_state, "accept_round": 1},
        SimpleNamespace(context=SimpleNamespace(toolbox=FakeToolBox(notes=[]))),
    )
    assert second.goto == "fallback"