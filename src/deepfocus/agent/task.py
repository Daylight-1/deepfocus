"""任务合同（TaskSpec）：长任务的“目标 / 约束 / 交付物 / 验收 / 预算”。

为什么单独一个模块：
- 合同是**验收门和监工的稳定依据**，不能和可变的 todo 计划混在一起；
- 合同字段固定、可校验，LLM 只负责填语义字段，代码负责兜底和校验。

第一版只放 agent 层（不碰 DB）；持久化靠 LangGraph checkpointer。
"""

from __future__ import annotations

import re
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

# 系统硬上限：合同不能把预算调到无限大
MAX_TOOL_CALLS = 8
MAX_SECONDS = 300

DeliverableType = Literal["note", "plan", "answer"]
AcceptanceKind = Literal[
    "answer_nonempty",
    "note_exists",
    "plan_days",
    "plan_total_minutes",
    "plan_day_minutes",
    "citation_present",
    "no_forbidden_tools",
]
TaskStatus = Literal["pending", "running", "blocked", "done", "failed"]


class Budget(BaseModel):
    """任务的资源上限；模型可以填小，但不能超过系统硬上限。"""

    max_tool_calls: int = Field(default=MAX_TOOL_CALLS, ge=1, le=MAX_TOOL_CALLS)
    max_seconds: int = Field(default=MAX_SECONDS, ge=1, le=MAX_SECONDS)


class Deliverable(BaseModel):
    """要交付的东西：笔记 / 计划 / 最终回答。"""

    type: DeliverableType
    title: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=50)
    days: int | None = Field(default=None, ge=1, le=31)
    required: bool = True

    @model_validator(mode="after")
    def _check_required_fields(self) -> "Deliverable":
        if self.type == "note" and not (self.title or "").strip():
            raise ValueError("note 交付物必须给 title")
        if self.type == "plan" and self.days is None:
            raise ValueError("plan 交付物必须给 days")
        return self


class AcceptanceCheck(BaseModel):
    """一条可执行的验收项；kind 是白名单，params 由代码按 kind 校验。"""

    kind: AcceptanceKind
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_params(self) -> "AcceptanceCheck":
        p = self.params
        if self.kind == "note_exists" and not str(p.get("title") or "").strip():
            raise ValueError("note_exists 需要 params.title")
        if self.kind == "plan_days":
            days = p.get("expected")
            if not isinstance(days, int) or days < 1:
                raise ValueError("plan_days 需要 params.expected（>=1 的整数）")
        if self.kind in ("plan_total_minutes", "plan_day_minutes"):
            limit = p.get("max")
            if not isinstance(limit, int) or limit < 1:
                raise ValueError(f"{self.kind} 需要 params.max（>=1 的整数）")
        if self.kind == "no_forbidden_tools":
            tools = p.get("tools")
            if not isinstance(tools, list) or not tools:
                raise ValueError("no_forbidden_tools 需要非空 params.tools")
        return self


class TaskSpec(BaseModel):
    """一份任务合同。"""

    task_id: str = Field(default_factory=lambda: uuid4().hex)
    objective: str = Field(min_length=1, max_length=500)
    constraints: list[str] = Field(default_factory=list, max_length=20)
    deliverables: list[Deliverable] = Field(min_length=1, max_length=10)
    acceptance: list[AcceptanceCheck] = Field(min_length=1, max_length=20)
    budget: Budget = Field(default_factory=Budget)
    status: TaskStatus = "pending"

    @model_validator(mode="after")
    def _check_cross_references(self) -> "TaskSpec":
        note_titles = {d.title for d in self.deliverables if d.type == "note" and d.title}
        has_plan = any(d.type == "plan" for d in self.deliverables)
        for check in self.acceptance:
            if check.kind == "note_exists":
                title = str(check.params.get("title") or "").strip()
                if title and title not in note_titles:
                    raise ValueError(f"note_exists 的 title「{title}」不在 note 交付物里")
            if check.kind in ("plan_days", "plan_total_minutes", "plan_day_minutes") and not has_plan:
                raise ValueError(f"{check.kind} 需要先有 plan 交付物")
        return self


class DeliverableDraft(BaseModel):
    """给 LLM 填的松散交付物：先不强制 title/days，归一化时再校验。"""

    type: DeliverableType
    title: str | None = None
    subject: str | None = None
    days: int | None = None
    required: bool = True


class AcceptanceDraft(BaseModel):
    """给 LLM 填的松散验收项；kind 仍然白名单，params 归一化时校验。"""

    kind: AcceptanceKind
    params: dict[str, Any] = Field(default_factory=dict)


class TaskSpecDraft(BaseModel):
    """LLM 结构化输出用的草稿；不能直接当合同用。"""

    objective: str = ""
    constraints: list[str] = Field(default_factory=list)
    deliverables: list[DeliverableDraft] = Field(default_factory=list)
    acceptance: list[AcceptanceDraft] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification: str = ""


def _inferred_note_title(text: str) -> str:
    """从「写一篇《X》笔记」里抽标题；抽不到就给通用标题。"""
    match = re.search(r"《([^》]{1,80})》", text or "")
    if match:
        return match.group(1).strip()
    return "学习笔记"


# 只有这些“写/建/整理”句式才补 note；避免把「笔记里…是怎么写的？」误判成写操作。
_NOTE_WRITE_RE = re.compile(
    r"(写|创建|新建|整理|合并|保存|更新)(一篇|一个|个)?[^。；\n]{0,30}笔记"
    r"|把[^。；\n]{0,40}(整理|合并|总结)[^。；\n]{0,10}(成|为)[^。；\n]{0,10}笔记"
)


def _has_note_write_intent(text: str) -> bool:
    return bool(_NOTE_WRITE_RE.search(text or ""))


_NOTE_FORBIDDEN_RE = re.compile(
    r"(不要|别|无需|不能).{0,10}(写|查|读|看|动|保存|更新).{0,8}(笔记|资料库)"
)


def _note_forbidden(text: str) -> bool:
    return bool(_NOTE_FORBIDDEN_RE.search(text or ""))


def spec_from_draft(draft: TaskSpecDraft, fallback_text: str = "") -> TaskSpec:
    """把草稿归一化成合法合同：丢弃非法项，缺省补 answer + answer_nonempty。"""
    objective = (draft.objective or fallback_text or "完成用户任务").strip()[:500]
    deliverables: list[Deliverable] = []
    for d in draft.deliverables:
        try:
            deliverables.append(
                Deliverable(
                    type=d.type,
                    title=(d.title or None),
                    subject=(d.subject or None),
                    days=d.days,
                    required=d.required,
                )
            )
        except ValueError:
            continue
    if not deliverables:
        deliverables = [Deliverable(type="answer")]

    # “不要写/不要查笔记”是硬约束：即使模型抽了 note，也要移除，避免弹写确认卡。
    if _note_forbidden(fallback_text):
        deliverables = [d for d in deliverables if d.type != "note"]
        if not deliverables:
            deliverables = [Deliverable(type="answer")]

    # 确定性兜底：模型有时把“写笔记”抽成 answer，导致合同不检查笔记。
    # 只在明确写/建/整理笔记时补，避免“笔记里是怎么写的”这种查询被误判。
    if (
        _has_note_write_intent(fallback_text)
        and not _note_forbidden(fallback_text)
        and not any(d.type == "note" for d in deliverables)
    ):
        deliverables.append(Deliverable(type="note", title=_inferred_note_title(fallback_text)))

    note_titles = {d.title for d in deliverables if d.type == "note" and d.title}
    has_plan = any(d.type == "plan" for d in deliverables)
    plan_days = next((d.days for d in deliverables if d.type == "plan"), None)

    acceptance: list[AcceptanceCheck] = []
    for a in draft.acceptance:
        if a.kind == "note_exists":
            title = str((a.params or {}).get("title") or "").strip()
            if title not in note_titles:
                continue
        if a.kind in ("plan_days", "plan_total_minutes", "plan_day_minutes") and not has_plan:
            continue
        try:
            acceptance.append(AcceptanceCheck(kind=a.kind, params=dict(a.params or {})))
        except ValueError:
            continue

    kinds = {c.kind for c in acceptance}
    if has_plan and plan_days and "plan_days" not in kinds:
        acceptance.append(AcceptanceCheck(kind="plan_days", params={"expected": plan_days}))
    if note_titles and "note_exists" not in {c.kind for c in acceptance}:
        acceptance.append(AcceptanceCheck(kind="note_exists", params={"title": next(iter(note_titles))}))
    if "answer_nonempty" not in {c.kind for c in acceptance}:
        acceptance.append(AcceptanceCheck(kind="answer_nonempty"))
    if not acceptance:
        acceptance = [AcceptanceCheck(kind="answer_nonempty")]

    constraints = [c.strip() for c in draft.constraints if (c or "").strip()][:20]
    return TaskSpec(
        objective=objective,
        constraints=constraints,
        deliverables=deliverables,
        acceptance=acceptance,
    )


def default_task_spec(user_text: str) -> TaskSpec:
    """简单问答的轻量合同：不抽字段，只保证“有正文 + 有上限”。"""
    objective = (user_text or "").strip() or "回答用户问题"
    return TaskSpec(
        objective=objective[:500],
        deliverables=[Deliverable(type="answer")],
        acceptance=[AcceptanceCheck(kind="answer_nonempty")],
    )


def render_task_spec(spec: TaskSpec) -> str:
    """把合同压成给模型看的一段文字；不替代验收，只做提示。"""
    constraints = "；".join(spec.constraints) if spec.constraints else "无"
    deliverables = "；".join(
        f"{d.type}" + (f"《{d.title}》" if d.title else "") + (f"（{d.days}天）" if d.days else "")
        for d in spec.deliverables
    )
    checks = "；".join(c.kind for c in spec.acceptance)
    return (
        f"【任务合同】\n"
        f"目标：{spec.objective}\n"
        f"约束：{constraints}\n"
        f"交付：{deliverables}\n"
        f"验收：{checks}\n"
        f"预算：工具调用≤{spec.budget.max_tool_calls} 次，耗时≤{spec.budget.max_seconds}s"
    )


__all__ = [
    "AcceptanceCheck",
    "AcceptanceDraft",
    "Budget",
    "Deliverable",
    "DeliverableDraft",
    "TaskSpec",
    "TaskSpecDraft",
    "default_task_spec",
    "render_task_spec",
    "spec_from_draft",
]