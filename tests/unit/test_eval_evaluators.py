"""评测判卷的回归：全文给裁判 / 引用 / 拒答。

2026-12-03 加：q01 的修复代码在 600 字之后，judge 只拿到 `answer[:600]`，
误判“模型没写完”。这里锁住“答案全文进判卷、预览只存 600”。
"""

from eval.agent.evaluators import evaluate_case


def _case(**extra):
    return {"id": "unit", **extra}


def _eval(answer, events=None, case=None):
    return evaluate_case(
        case or _case(),
        actual_tools=[],
        events=events or [],
        approvals=0,
        docs_payload={"documents": []},
        subject_names={},
        plans_payload=[],
        answer=answer,
    )


def test_full_answer_goes_to_judge_but_preview_is_600():
    text = "前" * 650 + "max_input_tokens=128000"
    result = _eval(text)
    assert result["answer"] == text
    assert len(result["answer_preview"]) == 600


def test_abstain_and_sources_are_programmatic_checks():
    result = _eval(
        "这个空间没有相关记录。",
        events=[
            {"type": "delta", "text": "这个空间没有相关记录。"},
            {"type": "sources", "items": [{"source_name": "笔记A.md"}]},
        ],
        case=_case(expect_abstain=True, expect_sources_any=["笔记A"]),
    )
    assert result["checks"]["abstain"] is True
    assert result["checks"]["sources"] is True


def test_answer_override_is_last_turn_not_concatenation():
    result = _eval(
        "最后一轮",
        events=[
            {"type": "delta", "text": "第一轮"},
            {"type": "delta", "text": "最后一轮"},
        ],
    )
    assert result["answer"] == "最后一轮"
    assert "第一轮" not in result["answer"]