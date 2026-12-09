"""验收门单测：笔记/计划/引用/回答/禁止工具 + 路由。"""

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from deepfocus.agent.acceptance import run_acceptance
from deepfocus.agent.nodes.accept import accept
from deepfocus.agent.task import AcceptanceCheck, Deliverable, TaskSpec


class FakeToolBox:
    def __init__(self, notes=None, plans=None, all_notes=None, plans_by_id=None):
        self.notes = notes if notes is not None else [{"title": "LangGraph 复习"}]
        # `all_notes`：模拟"空间里其实有这些笔记"，但 list_notes 只返回前 N 条（截断）
        self.all_notes = all_notes
        # `plans_by_id`：验收按 id 精确查（2026-12-09）
        self.plans_by_id = plans_by_id or {}
        self.plans = plans if plans is not None else [
            {"days": [
                {"items": [{"minutes": 90}]},
                {"items": [{"minutes": 90}]},
                {"items": [{"minutes": 90}]},
            ]}
        ]

    async def list_notes(self, limit=50):
        return {"status": "ok", "notes": self.notes}

    async def note_exists(self, title):
        """2026-12-09 起验收改用它按标题精确查；不存在于 all_notes 就算不存在。"""
        names = self.all_notes
        if names is None:
            names = [n.get("title") for n in self.notes]
        return {"status": "ok", "exists": title.removesuffix(".md") in names, "title": title}

    async def get_plan(self, plan_id):
        plan = self.plans_by_id.get(int(plan_id))
        if plan is None:
            return {"status": "empty", "plan": None}
        return {"status": "ok", "plan": plan}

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
    failures = await run_acceptance(_spec(), _state(), FakeToolBox(all_notes=[]))
    assert any("笔记《LangGraph 复习》不存在" in f for f in failures)


@pytest.mark.asyncio
async def test_note_exists_not_limited_by_list_truncation():
    """回归（2026-12-09）：验收不能再靠 `list_notes(limit=50)` 判存在。

    真实空间有 81 篇文档，`list_notes` 按标题排序后只返回前 50 条；
    新笔记标题排序靠后时，旧实现会报"不存在" → 假失败 → 触发一次无意义的修复。
    """
    # list_notes 只给 50 条（不含目标笔记），但库里确实有它
    truncated = [{"title": f"笔记{i:03d}"} for i in range(50)]
    toolbox = FakeToolBox(notes=truncated, all_notes=["笔记000", "LangGraph 复习"])

    failures = await run_acceptance(_spec(), _state(), toolbox)

    assert not any("不存在" in f for f in failures), f"被截断列表误判：{failures}"


@pytest.mark.asyncio
async def test_plan_total_over_limit_fails():
    plans = [{"days": [{"items": [{"minutes": 120}]}] * 4}]
    failures = await run_acceptance(_spec(), _state(), FakeToolBox(plans=plans))
    assert any("总时长" in f for f in failures)


@pytest.mark.asyncio
async def test_plan_acceptance_uses_saved_plan_id_not_latest():
    """回归（2026-12-09）：验收按 `save_plan` 返回的 id 查。

    空间里可能有多份计划（另一个科目、更晚的一周）。旧实现取 `list_plans()[0]`，
    会拿错对象 —— 这一版验收的是 3 天 / 每天 90 分钟，而"最近一份"是 5 天 / 每天 999 分钟。
    """
    wrong = {"plan_id": 9, "days": [{"items": [{"minutes": 999}]}] * 5}
    right = {"plan_id": 42, "days": [{"items": [{"minutes": 90}]}] * 3}
    toolbox = FakeToolBox(plans=[wrong], plans_by_id={42: right})

    state = {**_state(cited=[{"chunk_id": 1}]), "last_saved_plan_id": 42}
    failures = await run_acceptance(_spec(), state, toolbox)

    assert failures == [], f"验收拿错了计划：{failures}"


@pytest.mark.asyncio
async def test_plan_acceptance_falls_back_when_nothing_saved():
    """本轮没保存计划（只改笔记）时，仍按"最近一份"兜底，不因为缺 id 就失败。"""
    state = {**_state(cited=[{"chunk_id": 1}]), "last_saved_plan_id": 0}
    failures = await run_acceptance(_spec(), state, FakeToolBox())
    assert failures == []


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
    first = await accept(bad_state, SimpleNamespace(context=SimpleNamespace(toolbox=FakeToolBox(all_notes=[]))))
    assert first.goto == "chat_model"

    second = await accept(
        {**bad_state, "accept_round": 1},
        SimpleNamespace(context=SimpleNamespace(toolbox=FakeToolBox(all_notes=[]))),
    )
    assert second.goto == "fallback"