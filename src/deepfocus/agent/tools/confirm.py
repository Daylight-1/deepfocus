"""工具层确认结果的统一解析（save_plan / delete_plan / write_note / delete_note 共用）。

放在独立模块的原因：`interrupt()` 的 resume 值有四五种形态（老的 True/False、
新的 {"decision": ...}、带 days 的 edit），四个工具各自解析一遍必然漂。
"""

from __future__ import annotations


def parse_decision(raw) -> tuple[str, str, list | None]:
    """把 `interrupt()` 的 resume 值统一成 (动作, 理由, 用户改后的条目)。

    兼容这些形态：
      True / False                          → approve / reject（老调用、已有工具测试）
      {"decision": "approve"}               → approve
      {"decision": "edit", "days": [...]}   → edit + 改后的整份条目（计划才有）
      {"decision": "reject", "message": …}  → reject + 理由（理由要回灌，否则模型只会原样再来一遍）
    """
    if isinstance(raw, dict):
        decision = str(raw.get("decision") or "").strip().lower()
        message = str(raw.get("message") or "").strip()
        if decision in {"edit", "revise"}:
            days = raw.get("days")
            return "edit", message, list(days) if isinstance(days, list) else None
        if decision in {"approve", "ok", "yes", "true"}:
            return "approve", "", None
        return "reject", message, None
    return ("approve", "", None) if raw else ("reject", "", None)