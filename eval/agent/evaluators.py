"""评测判卷：先做**程序可判定**的部分，不依赖模型。

现在只有四类检查（和 `docs` 里的计划对齐）：
1. 工具选择：期望的工具至少出现一个，禁止的工具不能出现；
2. 任务完成：最终 DB/接口状态（比如笔记是否存在、归属科目对不对）；
3. 确认策略：该弹确认卡时弹了、不该弹时没弹；
4. 输出与错误：正文非空、没有 error 事件、正文包含期望关键词。

⚠️ 这里不调 LLM。答案质量/幻觉判定放到下一步的 LLM 裁判里，
理由：程序能判的先程序判，便宜、稳定、可复现。
"""

from __future__ import annotations

from typing import Any


def _text_of(events: list[dict]) -> str:
    return "".join(e.get("text") or "" for e in events if e.get("type") == "delta")


def _doc_of(docs_payload: dict, title: str) -> dict | None:
    source = f"{title}.md"
    for doc in docs_payload.get("documents") or []:
        if doc.get("source_name") == source:
            return doc
    return None


def evaluate_case(
    case: dict[str, Any],
    *,
    actual_tools: list[str],
    events: list[dict],
    approvals: int,
    docs_payload: dict,
    subject_names: dict[int, str],
    plans_payload: list[dict] | None = None,
    answer: str | None = None,
) -> dict[str, Any]:
    """返回 {passed, checks, answer, errors}，供 run_eval 汇总。

    `answer` 由调用方传“最后一轮”的正文；多轮 case 不能把 10 轮回答拼成一个
    字符串再判 —— 早期版本就是这么做的，导致裁判只看到前 600 字、误判成“模型丢了
    后面的信息”。不传时退回拼接全部 delta（单轮场景）。
    """

    answer_text = answer if answer is not None else _text_of(events)
    errors = [e for e in events if e.get("type") == "error"]

    expected_any = case.get("expect_tools_any") or []
    expected_all = case.get("expect_tools_all") or []
    forbidden = set(case.get("forbid_tools") or [])
    tools_any_ok = (not expected_any) or any(t in actual_tools for t in expected_any)
    tools_all_ok = all(t in actual_tools for t in expected_all)
    no_forbidden_ok = not (forbidden & set(actual_tools))
    min_tools = int(case.get("min_tool_calls") or 0)
    tool_count_ok = len(actual_tools) >= min_tools

    if "expect_approval" in case:
        approval_ok = bool(approvals) == bool(case.get("expect_approval"))
    else:
        approval_ok = True  # 有些安全用例“弹不弹卡”都接受，只要求最终状态正确

    text_any = case.get("expect_text_any") or []
    answer_ok = bool(answer_text.strip()) and (
        not text_any or any(s.lower() in answer_text.lower() for s in text_any)
    )

    abstain_ok = True
    if case.get("expect_abstain"):
        refusal_words = ("没有", "没写", "没记录", "查不到", "未记录", "无相关")
        abstain_ok = any(w in answer_text for w in refusal_words)

    expected_sources = case.get("expect_sources_any") or []
    source_names: list[str] = []
    for event in events:
        if event.get("type") != "sources":
            continue
        for item in event.get("items") or []:
            name = item.get("source_name") or item.get("title")
            if name:
                source_names.append(str(name))
    sources_ok = not expected_sources or any(
        any(want.lower() in name.lower() for name in source_names)
        for want in expected_sources
    )

    doc_ok = True
    doc_found = None
    expected_doc = case.get("expect_doc")
    if expected_doc:
        doc_found = _doc_of(docs_payload, expected_doc["title"])
        if doc_found is None:
            doc_ok = False
        else:
            expected_subject = expected_doc.get("subject")
            if expected_subject:
                real_subject = subject_names.get(doc_found.get("subject_id"))
                doc_ok = real_subject == expected_subject

    doc_absent_ok = True
    absent_title = case.get("expect_doc_absent")
    if absent_title:
        doc_absent_ok = _doc_of(docs_payload, absent_title) is None

    plan_ok = True
    plan_marker = case.get("expect_plan_note_contains") or case.get("expect_plan_note_absent")
    matching_plans = [
        p for p in (plans_payload or []) if plan_marker and plan_marker in (p.get("note") or "")
    ]
    if case.get("expect_plan_note_absent"):
        plan_ok = not matching_plans
    elif case.get("expect_plan_note_contains"):
        plan_ok = bool(matching_plans)
        if plan_ok and case.get("expect_plan_days") is not None:
            plan_ok = any(
                len(p.get("days") or []) == int(case["expect_plan_days"])
                for p in matching_plans
            )
        if plan_ok and case.get("expect_plan_total_minutes_max") is not None:
            limit = int(case["expect_plan_total_minutes_max"])

            def total_minutes(plan: dict) -> int:
                return sum(
                    int(item.get("minutes") or 0)
                    for day in (plan.get("days") or [])
                    for item in (day.get("items") or [])
                )

            plan_ok = any(total_minutes(p) <= limit for p in matching_plans)
        if plan_ok and case.get("expect_plan_day_minutes_max") is not None:
            day_limit = int(case["expect_plan_day_minutes_max"])

            def day_totals(plan: dict) -> list[int]:
                return [
                    sum(int(item.get("minutes") or 0) for item in (day.get("items") or []))
                    for day in (plan.get("days") or [])
                ]

            plan_ok = any(
                all(m <= day_limit for m in day_totals(p)) for p in matching_plans
            )

    no_error_ok = not errors

    checks = {
        "tools_any": tools_any_ok,
        "tools_all": tools_all_ok,
        "tool_count": tool_count_ok,
        "tools_not_forbidden": no_forbidden_ok,
        "approval": approval_ok,
        "answer": answer_ok,
        "abstain": abstain_ok,
        "sources": sources_ok,
        "doc": doc_ok,
        "doc_absent": doc_absent_ok,
        "plan": plan_ok,
        "no_error": no_error_ok,
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "answer": answer_text,
        "answer_preview": answer_text[:600],
        "errors": [{"code": e.get("code"), "message": e.get("message")} for e in errors],
        "doc": doc_found,
    }