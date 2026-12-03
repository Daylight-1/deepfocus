"""任务执行步骤（Todo）：把 TaskSpec 拆成可跟踪的 checklist。

第一版是**确定性拆解**：按交付物生成步骤，工具执行后自动推进状态。
不额外调 LLM；以后需要模型自定义步骤，再加 `write_todos` 工具。
"""

from __future__ import annotations

import json
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from deepfocus.agent.task import TaskSpec

StepStatus = Literal["pending", "running", "done", "failed", "skipped"]


class TaskStep(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:8])
    title: str
    tools: list[str] = Field(default_factory=list)
    status: StepStatus = "pending"


def _step(title: str, tools: list[str] | None = None) -> TaskStep:
    return TaskStep(title=title, tools=tools or [])


def build_task_steps(spec: TaskSpec) -> list[TaskStep]:
    """按交付物生成步骤；去重，保证 checklist 可读。"""
    steps: list[TaskStep] = []
    seen: set[tuple[str, tuple[str, ...]]] = set()

    def add(title: str, tools: list[str] | None = None) -> None:
        key = (title, tuple(tools or []))
        if key in seen:
            return
        seen.add(key)
        steps.append(_step(title, tools))

    for d in spec.deliverables:
        if d.type == "note":
            add(f"检索《{d.title}》所需资料", ["search_notes", "read_note", "fetch_chunk_context"])
            add(f"写入笔记《{d.title}》", ["write_note"])
            add(f"核对笔记《{d.title}》", [])
        elif d.type == "plan":
            add("查看最近学习统计", ["get_study_stats"])
            add("保存学习计划", ["save_plan"])
            add("核对计划天数与时长", [])
    add("按合同验收", [])
    return steps


def advance_steps(steps: list[dict], tool_names: list[str]) -> list[dict]:
    """工具成功执行后，把对应 pending 步骤标 done。不覆盖 failed/skipped。"""
    incoming = set(tool_names)
    out: list[dict] = []
    for raw in steps:
        step = TaskStep.model_validate(raw)
        if step.status == "pending" and any(t in incoming for t in step.tools):
            step.status = "done"
        out.append(step.model_dump())
    return out


def mark_accept(steps: list[dict], failures: list[str]) -> list[dict]:
    """验收节点更新最后一步：通过 done，失败 failed。"""
    out = [TaskStep.model_validate(s) for s in steps]
    for step in out:
        if step.title == "按合同验收":
            step.status = "failed" if failures else "done"
            break
    return [s.model_dump() for s in out]


def successful_tool_names(messages: list) -> list[str]:
    """本轮成功（status=ok）的工具名；denied/degraded/empty 不推进步骤。"""
    from langchain_core.messages import ToolMessage

    names: list[str] = []
    for msg in messages:
        if not isinstance(msg, ToolMessage) or not msg.name or not isinstance(msg.content, str):
            continue
        try:
            body = json.loads(msg.content)
        except json.JSONDecodeError:
            continue
        if body.get("status") == "ok":
            names.append(msg.name)
    return names


def render_task_steps(steps: list[dict]) -> str:
    if not steps:
        return ""
    icon = {"pending": "□", "running": "▶", "done": "✓", "failed": "✗", "skipped": "–"}
    lines = [f"{icon.get(s.get('status'), '?')} {s.get('title')}" for s in steps]
    return "【执行步骤】\n" + "\n".join(lines)


__all__ = [
    "TaskStep",
    "advance_steps",
    "build_task_steps",
    "mark_accept",
    "render_task_steps",
    "successful_tool_names",
]