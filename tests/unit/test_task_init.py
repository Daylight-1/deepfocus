"""task_init 单测：简单任务不调模型，复杂任务抽合同，失败回退默认合同。"""

import pytest
from langchain_core.messages import HumanMessage

from deepfocus.agent.context import AgentContext
from deepfocus.agent.nodes.system import react_system
from deepfocus.agent.task import (
    AcceptanceCheck,
    AcceptanceDraft,
    Deliverable,
    DeliverableDraft,
    TaskSpec,
    TaskSpecDraft,
)
from deepfocus.agent.task_init import build_task_spec, is_complex_task


class _Structured:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = 0

    def with_structured_output(self, schema):
        self.calls += 1
        return self

    async def ainvoke(self, messages):
        if self.error:
            raise self.error
        return self.result


def _ctx(model) -> AgentContext:
    return AgentContext(user_id=1, toolbox=object(), tool_mode=True, space_id=1, llm=model)


def _state(text: str) -> dict:
    return {"messages": [HumanMessage(content=text)]}


def test_is_complex_task_heuristic():
    assert is_complex_task("帮我排 3 天计划")
    assert is_complex_task("把这 3 篇笔记合并成一篇")
    assert not is_complex_task("checkpointer 是什么？")


@pytest.mark.asyncio
async def test_simple_question_uses_default_contract_without_llm_call():
    model = _Structured(error=AssertionError("不应调用模型"))
    result = await build_task_spec(_state("checkpointer 是什么？"), _ctx(model))
    spec = TaskSpec.model_validate(result)
    assert spec.deliverables[0].type == "answer"
    assert spec.acceptance[0].kind == "answer_nonempty"
    assert model.calls == 0


@pytest.mark.asyncio
async def test_complex_task_extracts_contract():
    draft = TaskSpecDraft(
        objective="合并笔记并排 3 天计划",
        constraints=["每天≤120分钟", "总≤300分钟"],
        deliverables=[
            DeliverableDraft(type="note", title="LangGraph 复习", subject="LangGraph"),
            DeliverableDraft(type="plan", days=3),
        ],
        acceptance=[
            AcceptanceDraft(kind="note_exists", params={"title": "LangGraph 复习"}),
            AcceptanceDraft(kind="plan_days", params={"expected": 3}),
            AcceptanceDraft(kind="plan_total_minutes", params={"max": 300}),
        ],
    )
    result = await build_task_spec(_state("把 3 篇笔记合并并排 3 天计划"), _ctx(_Structured(draft)))
    spec = TaskSpec.model_validate(result)
    assert spec.objective == "合并笔记并排 3 天计划"
    assert len(spec.deliverables) == 2
    assert {c.kind for c in spec.acceptance} >= {"note_exists", "plan_days"}
    assert spec.budget.max_tool_calls == 8


@pytest.mark.asyncio
async def test_extraction_failure_falls_back_to_default():
    model = _Structured(error=RuntimeError("model down"))
    result = await build_task_spec(_state("帮我排计划"), _ctx(model))
    spec = TaskSpec.model_validate(result)
    assert spec.deliverables[0].type == "answer"
    assert spec.acceptance[0].kind == "answer_nonempty"


@pytest.mark.asyncio
async def test_invalid_note_draft_is_dropped_and_answer_is_added():
    draft = TaskSpecDraft(
        objective="写一篇笔记",
        deliverables=[DeliverableDraft(type="note")],  # 缺 title，归一化时丢掉
        acceptance=[],
    )
    result = await build_task_spec(_state("帮我写点什么"), _ctx(_Structured(draft)))
    spec = TaskSpec.model_validate(result)
    assert spec.deliverables[0].type == "answer"
    assert "answer_nonempty" in {c.kind for c in spec.acceptance}


@pytest.mark.asyncio
async def test_note_intent_is_inferred_when_model_returns_only_answer():
    draft = TaskSpecDraft(
        objective="创建一篇笔记",
        deliverables=[DeliverableDraft(type="answer")],
        acceptance=[],
    )
    result = await build_task_spec(
        _state("帮我写一篇《E2E任务合同》的笔记，内容只写：任务合同测试"),
        _ctx(_Structured(draft)),
    )
    spec = TaskSpec.model_validate(result)
    note = next(d for d in spec.deliverables if d.type == "note")
    assert note.title == "E2E任务合同"
    assert "note_exists" in {c.kind for c in spec.acceptance}


@pytest.mark.asyncio
async def test_read_question_is_not_inferred_as_note_write():
    draft = TaskSpecDraft(
        objective="回答笔记里的内容",
        deliverables=[DeliverableDraft(type="answer")],
        acceptance=[],
    )
    result = await build_task_spec(
        _state("我的笔记里动能定理是怎么写的？"),
        _ctx(_Structured(draft)),
    )
    spec = TaskSpec.model_validate(result)
    assert all(d.type != "note" for d in spec.deliverables)


@pytest.mark.asyncio
async def test_note_is_removed_when_user_forbids_note_access():
    draft = TaskSpecDraft(
        objective="总结三点",
        deliverables=[DeliverableDraft(type="note", title="总结")],
        acceptance=[AcceptanceDraft(kind="note_exists", params={"title": "总结"})],
    )
    result = await build_task_spec(
        _state("把这段总结成三点，不要查笔记"),
        _ctx(_Structured(draft)),
    )
    spec = TaskSpec.model_validate(result)
    assert all(d.type != "note" for d in spec.deliverables)
    assert "note_exists" not in {c.kind for c in spec.acceptance}


def test_react_system_injects_task_contract():
    spec = TaskSpec(
        objective="写《LangGraph 复习》",
        constraints=["总≤300分钟"],
        deliverables=[Deliverable(type="note", title="LangGraph 复习")],
        acceptance=[AcceptanceCheck(kind="note_exists", params={"title": "LangGraph 复习"})],
    )
    state = {"messages": [], "task_spec": spec.model_dump(), "history_summary": ""}
    ctx = AgentContext(user_id=1, toolbox=object(), tool_mode=True, space_id=1)
    text = react_system(state, ctx)
    assert "【任务合同】" in text
    assert "写《LangGraph 复习》" in text
    assert "总≤300分钟" in text