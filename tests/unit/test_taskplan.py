"""Todo/步骤单测：从合同拆步骤、工具推进、验收标记。"""

from langchain_core.messages import ToolMessage

from deepfocus.agent.task import AcceptanceCheck, Deliverable, TaskSpec
from deepfocus.agent.taskplan import (
    advance_steps,
    build_task_steps,
    mark_accept,
    render_task_steps,
    successful_tool_names,
)


def _spec() -> TaskSpec:
    return TaskSpec(
        objective="写笔记 + 排计划",
        deliverables=[
            Deliverable(type="note", title="LangGraph 复习"),
            Deliverable(type="plan", days=3),
        ],
        acceptance=[
            AcceptanceCheck(kind="note_exists", params={"title": "LangGraph 复习"}),
            AcceptanceCheck(kind="plan_days", params={"expected": 3}),
        ],
    )


def test_build_steps_covers_note_plan_and_accept():
    steps = [s.model_dump() for s in build_task_steps(_spec())]
    titles = [s["title"] for s in steps]
    assert any("检索《LangGraph 复习》" in t for t in titles)
    assert any("写入笔记《LangGraph 复习》" in t for t in titles)
    assert any("保存学习计划" in t for t in titles)
    assert titles[-1] == "按合同验收"


def test_advance_steps_marks_matching_pending_step_done():
    steps = [s.model_dump() for s in build_task_steps(_spec())]
    steps = advance_steps(steps, ["search_notes"])
    assert any(s["status"] == "done" and "检索" in s["title"] for s in steps)
    assert not any(s["status"] == "done" and "写入" in s["title"] for s in steps)


def test_mark_accept_sets_last_step():
    steps = [s.model_dump() for s in build_task_steps(_spec())]
    failed = mark_accept(steps, ["计划天数不对"])
    assert failed[-1]["status"] == "failed"
    passed = mark_accept(steps, [])
    assert passed[-1]["status"] == "done"


def test_successful_tool_names_ignores_denied_and_degraded():
    messages = [
        ToolMessage(content='{"status":"ok"}', tool_call_id="1", name="search_notes"),
        ToolMessage(content='{"status":"denied"}', tool_call_id="2", name="write_note"),
        ToolMessage(content='{"status":"degraded"}', tool_call_id="3", name="save_plan"),
    ]
    assert successful_tool_names(messages) == ["search_notes"]


def test_render_steps_uses_checkbox_icons():
    steps = [{"title": "A", "status": "done", "tools": []}, {"title": "B", "status": "pending", "tools": []}]
    text = render_task_steps(steps)
    assert "✓ A" in text
    assert "□ B" in text