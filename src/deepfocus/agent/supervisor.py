"""运行管控（Supervisor）：重复调用 / 时长预算。

第一版只做程序可判的两件事：
1. 同一工具 + 同一参数连续 3 次 → 停；
2. 任务耗时超过 TaskSpec.budget.max_seconds → 停。
不在这里做“目标是否跑偏”的 LLM 判断（贵且不稳定）。
"""

from __future__ import annotations

import json
import time

from langchain_core.messages import AIMessage

from deepfocus.agent.state import ChatState
from deepfocus.agent.task import Budget, TaskSpec

REPEAT_LIMIT = 3

# 只对有副作用的工具做“原地打转”检测；只读工具重复查由 8 轮预算兜底。
# 只读重复虽然浪费，但直接 fallback 会破坏“查不到也要解释”的答案质量。
SIDE_EFFECT_TOOLS = {
    "write_note",
    "delete_note",
    "save_plan",
    "delete_plan",
    "create_questions",
    "remember_global",
    "remember_space",
}


def call_signatures(turn_messages: list) -> list[str]:
    """从最近一条带 tool_calls 的 AIMessage 提取签名。"""
    for msg in reversed(turn_messages):
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            out = []
            for call in msg.tool_calls:
                args = json.dumps(call.get("args") or {}, ensure_ascii=False, sort_keys=True)
                out.append(f"{call.get('name')}:{args}")
            return out
    return []


def append_signatures(existing: list[str], turn_messages: list) -> list[str]:
    return (list(existing) + call_signatures(turn_messages))[-30:]


def repeated_call(signatures: list[str], limit: int = REPEAT_LIMIT) -> bool:
    if len(signatures) < limit:
        return False
    tail = signatures[-limit:]
    return len(set(tail)) == 1


def budget_seconds(state: ChatState) -> int:
    data = state.get("task_spec")
    if not data:
        return Budget().max_seconds
    try:
        return TaskSpec.model_validate(data).budget.max_seconds
    except Exception:  # noqa: BLE001
        return Budget().max_seconds


def supervisor_reasons(state: ChatState, now: float | None = None) -> list[str]:
    reasons: list[str] = []
    signatures = state.get("tool_signatures") or []
    side_effects = [
        s for s in signatures
        if s.split(":", 1)[0] in SIDE_EFFECT_TOOLS
    ]
    if repeated_call(side_effects):
        reasons.append(f"有副作用工具连续调用 {REPEAT_LIMIT} 次，判定为原地打转")

    started = state.get("task_started_at")
    if started:
        elapsed = float(now if now is not None else time.time()) - float(started)
        if elapsed > budget_seconds(state):
            reasons.append(f"任务耗时 {elapsed:.0f}s 超过预算 {budget_seconds(state)}s")
    return reasons


__all__ = [
    "append_signatures",
    "budget_seconds",
    "call_signatures",
    "repeated_call",
    "supervisor_reasons",
]