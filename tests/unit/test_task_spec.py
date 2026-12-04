"""任务合同（TaskSpec）单测：字段校验、跨引用、预算上限、默认合同。"""

import pytest
from pydantic import ValidationError

from deepfocus.agent.task import (
    AcceptanceCheck,
    Budget,
    Deliverable,
    TaskSpec,
    default_task_spec,
    render_task_spec,
)


def _note_plan_spec(**overrides) -> TaskSpec:
    data = {
        "objective": "合并笔记并排 3 天计划",
        "constraints": ["每天≤120分钟", "总时长≤300分钟"],
        "deliverables": [
            Deliverable(type="note", title="LangGraph 复习", subject="LangGraph"),
            Deliverable(type="plan", days=3),
        ],
        "acceptance": [
            AcceptanceCheck(kind="note_exists", params={"title": "LangGraph 复习"}),
            AcceptanceCheck(kind="plan_days", params={"expected": 3}),
            AcceptanceCheck(kind="plan_total_minutes", params={"max": 300}),
            AcceptanceCheck(kind="plan_day_minutes", params={"max": 120}),
        ],
    }
    data.update(overrides)
    return TaskSpec(**data)


def test_default_task_spec_is_lightweight():
    spec = default_task_spec("checkpointer 是什么？")
    assert spec.objective == "checkpointer 是什么？"
    assert spec.deliverables[0].type == "answer"
    assert spec.acceptance[0].kind == "answer_nonempty"
    assert spec.budget.max_tool_calls == 8


def test_valid_note_plan_contract():
    spec = _note_plan_spec()
    assert spec.task_id
    assert spec.status == "pending"
    assert spec.budget.max_seconds == 300
    assert len(spec.deliverables) == 2


def test_note_deliverable_requires_title():
    with pytest.raises(ValidationError, match="note 交付物必须给 title"):
        Deliverable(type="note")


def test_plan_deliverable_requires_days():
    with pytest.raises(ValidationError, match="plan 交付物必须给 days"):
        Deliverable(type="plan")


def test_unknown_acceptance_kind_is_rejected():
    with pytest.raises(ValidationError):
        AcceptanceCheck(kind="run_anything", params={})


def test_plan_days_requires_expected():
    with pytest.raises(ValidationError, match="plan_days 需要"):
        AcceptanceCheck(kind="plan_days", params={})


def test_plan_acceptance_requires_plan_deliverable():
    with pytest.raises(ValidationError, match="需要先有 plan 交付物"):
        TaskSpec(
            objective="只写笔记",
            deliverables=[Deliverable(type="note", title="X")],
            acceptance=[AcceptanceCheck(kind="plan_days", params={"expected": 3})],
        )


def test_note_acceptance_title_must_match_deliverable():
    with pytest.raises(ValidationError, match="不在 note 交付物里"):
        TaskSpec(
            objective="写笔记",
            deliverables=[Deliverable(type="note", title="A")],
            acceptance=[AcceptanceCheck(kind="note_exists", params={"title": "B"})],
        )


def test_budget_cannot_exceed_system_cap():
    with pytest.raises(ValidationError):
        Budget(max_tool_calls=9, max_seconds=300)


def test_render_contains_objective_constraints_and_acceptance():
    text = render_task_spec(_note_plan_spec())
    assert "合并笔记并排 3 天计划" in text
    assert "每天≤120分钟" in text
    assert "plan_days" in text
    assert "工具调用≤8 次" in text