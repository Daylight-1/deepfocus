"""任务验收：按 TaskSpec 检查最终状态，返回失败原因（空列表 = 通过）。

原则：**程序能判的不交给模型**；这里只做确定性检查。
"""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from deepfocus.agent.state import ChatState
from deepfocus.agent.task import AcceptanceCheck, TaskSpec


def _current_turn(messages: list) -> list:
    """只取最后一条 HumanMessage 之后的消息；不 import nodes 包，避免循环依赖。"""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i + 1:]
    return messages


def _last_ai_text(state: ChatState) -> str:
    for message in reversed(state.get("messages") or []):
        if isinstance(message, AIMessage):
            return (message.content if isinstance(message.content, str) else str(message.content)).strip()
    return ""


def _plan_minutes(plan: dict) -> tuple[int, list[int]]:
    days = plan.get("days") or []
    per_day: list[int] = []
    for day in days:
        total = 0
        for item in day.get("items") or []:
            try:
                total += int(item.get("minutes") or 0)
            except (TypeError, ValueError):
                continue
        per_day.append(total)
    return sum(per_day), per_day


async def _check_one(
    check: AcceptanceCheck,
    spec: TaskSpec,
    state: ChatState,
    toolbox,
) -> str | None:
    """通过返回 None；失败返回原因。"""
    kind = check.kind

    if kind == "answer_nonempty":
        return None if _last_ai_text(state) else "最终回答为空"

    if kind == "citation_present":
        return None if (state.get("cited_chunks") or []) else "回答没有引用任何资料"

    if kind == "no_forbidden_tools":
        forbidden = set((check.params or {}).get("tools") or [])
        used = {
            m.name
            for m in _current_turn(state.get("messages") or [])
            if isinstance(m, ToolMessage) and m.name
        }
        bad = sorted(used & forbidden)
        return f"调用了禁止工具：{bad}" if bad else None

    if kind == "note_exists":
        title = str((check.params or {}).get("title") or "").strip()
        # ⚠️ 2026-12-09：改成按标题**精确查**。
        # 原来用 `list_notes(limit=50)` 判存在，而那个接口按标题排序并截断 ——
        # 空间文档超过 50 篇时，新写的笔记只要排序靠后就"不存在"，验收会假失败。
        checker = getattr(toolbox, "note_exists", None)
        if not callable(checker):
            return "验收失败：工具箱不支持按标题查笔记"
        try:
            payload = await checker(title)
        except Exception as exc:  # noqa: BLE001
            return f"查笔记失败：{type(exc).__name__}"
        if payload.get("status") != "ok":
            return f"查笔记失败：{payload.get('status')}"
        return None if payload.get("exists") else f"笔记《{title}》不存在"

    if kind in ("plan_days", "plan_total_minutes", "plan_day_minutes"):
        # ⚠️ 2026-12-09：优先按 `save_plan` 返回的 plan_id 精确查。
        # 原来直接取 `list_plans()[0]`（最近一份）—— 多科目/多周时会验错对象：
        # 保存的是 A 科目第 12 周，验收却拿 B 科目第 13 周去算天数/分钟。
        plan = None
        saved_id = int(state.get("last_saved_plan_id") or 0)
        if saved_id:
            getter = getattr(toolbox, "get_plan", None)
            if callable(getter):
                try:
                    one = await getter(saved_id)
                except Exception as exc:  # noqa: BLE001
                    return f"查计划失败：{type(exc).__name__}"
                if one.get("status") == "ok" and one.get("plan"):
                    plan = one["plan"]
                elif one.get("status") == "empty":
                    return "刚保存的计划查不到（可能已被删除或替换）"
        if plan is None:
            try:
                payload = await toolbox.list_plans(limit=20)
            except Exception as exc:  # noqa: BLE001
                return f"查计划失败：{type(exc).__name__}"
            plans = payload.get("plans") or []
            if payload.get("status") != "ok" or not plans:
                return "没有查到计划"
            plan = plans[0]  # 兜底：本轮没保存过计划（例如只改笔记）
        total, per_day = _plan_minutes(plan)
        if kind == "plan_days":
            expected = int((check.params or {}).get("expected") or 0)
            actual = len(plan.get("days") or [])
            return None if actual == expected else f"计划天数 {actual} != {expected}"
        if kind == "plan_total_minutes":
            limit = int((check.params or {}).get("max") or 0)
            return None if total <= limit else f"计划总时长 {total} > {limit}"
        limit = int((check.params or {}).get("max") or 0)
        bad = [v for v in per_day if v > limit]
        return None if not bad else f"单日时长超限：{bad} > {limit}"

    return f"未知验收项：{kind}"


async def run_acceptance(spec: TaskSpec, state: ChatState, toolbox) -> list[str]:
    failures: list[str] = []
    for check in spec.acceptance:
        reason = await _check_one(check, spec, state, toolbox)
        if reason:
            failures.append(reason)
    return failures