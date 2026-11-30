"""运维指标服务的纯函数测试（不连库）。

重点锁两件事：
1. **N/A ≠ 0** —— 没有数据必须返回 None，不能返回 0（否则"没请求"会显示成"0ms"）
2. **判词要带数字，且区分故障与非故障** —— 零召回高不是故障，是知识库缺内容
"""

from deepfocus.services import metrics_service
from deepfocus.services.metrics_service import _judge, _judge_tools, _r, tool_metrics


def base_metrics(**over) -> dict:
    m = {
        "window_hours": 24,
        "total_requests": 100,
        "latency_ms": {"p50": 300.0, "p95": 500.0, "p99": 900.0, "max": 1200},
        "status": {"ok": 90, "empty": 10, "degraded": 0},
        "rates": {"degraded": 0.0, "zero_recall": 0.1},
        "context": {"avg_chunks": 8.0, "avg_backfilled": 2.0, "backfill_rate": 0.6},
    }
    m.update(over)
    return m


def test_r_keeps_none():
    # 这条是整个文件的重点：没数据 ≠ 零
    assert _r(None) is None
    assert _r(0) == 0
    assert _r(12.345) == 12.3
    assert _r(12.345, 2) == 12.35


def test_no_requests_returns_single_note():
    notes = _judge(base_metrics(total_requests=0))
    assert len(notes) == 1
    assert "没有检索请求" in notes[0]


def test_healthy_metrics_produce_no_notes():
    assert _judge(base_metrics()) == []


def test_slow_p95_is_flagged_with_number():
    notes = _judge(base_metrics(latency_ms={"p50": 300.0, "p95": 1200.0, "p99": 2000.0, "max": 2500}))
    assert any("1200ms" in n and "P95" in n for n in notes), notes


def test_degraded_rate_over_threshold_flagged():
    notes = _judge(base_metrics(rates={"degraded": 0.2, "zero_recall": 0.1}))
    assert any("失败率" in n for n in notes), notes


def test_high_zero_recall_says_not_a_fault():
    # 零召回高是"知识库缺内容"，必须明说不是故障 —— 否则值班的人会去查服务
    notes = _judge(base_metrics(rates={"degraded": 0.0, "zero_recall": 0.45}))
    hit = [n for n in notes if "零召回" in n]
    assert hit, notes
    assert "不是故障" in hit[0]


def test_too_many_context_chunks_flagged():
    notes = _judge(base_metrics(context={"avg_chunks": 15.0, "avg_backfilled": 5.0, "backfill_rate": 0.9}))
    assert any("上下文" in n and "RAG_SECTION_EXPAND_WINDOW" in n for n in notes), notes


def test_long_tail_flagged_when_max_far_exceeds_p95():
    notes = _judge(base_metrics(latency_ms={"p50": 300.0, "p95": 500.0, "p99": 900.0, "max": 2000}))
    assert any("长尾" in n for n in notes), notes


def test_no_long_tail_note_when_max_close_to_p95():
    notes = _judge(base_metrics(latency_ms={"p50": 300.0, "p95": 500.0, "p99": 600.0, "max": 700}))
    assert not any("长尾" in n for n in notes), notes


# ---------------------------------------------------------------- 工具调用（2026-11-30）

def tool_base(**over) -> dict:
    m = {
        "window_hours": 24,
        "total_calls": 40,
        "latency_ms": {"p50": 120.0, "p95": 400.0, "p99": 700.0, "max": 900},
        "status": {"ok": 37, "empty": 0, "degraded": 2, "denied": 1},
        "rates": {"degraded": 0.05, "denied": 0.025},
        "result_chars": {"avg": 1200.0, "max": 4000},
        "by_tool": [],
    }
    m.update(over)
    return m


def test_no_tool_calls_returns_single_note():
    notes = _judge_tools(tool_base(total_calls=0))
    assert len(notes) == 1
    assert "没有工具调用" in notes[0]


def test_healthy_tools_produce_no_notes():
    assert _judge_tools(tool_base()) == []


def test_tool_degraded_rate_flagged_with_numbers():
    notes = _judge_tools(tool_base(total_calls=10, rates={"degraded": 0.2, "denied": 0.0}, status={"ok": 8, "empty": 0, "degraded": 2, "denied": 0}))
    assert any("失败率" in n and "2/10" in n for n in notes), notes


def test_tool_slow_p95_flagged():
    notes = _judge_tools(tool_base(latency_ms={"p50": 200.0, "p95": 5000.0, "p99": 6000.0, "max": 9000}))
    assert any("P95" in n and "3s" in n for n in notes), notes


def test_tool_large_result_chars_flagged():
    notes = _judge_tools(tool_base(result_chars={"avg": 6200.0, "max": 8000}))
    assert any("上下文预算" in n for n in notes), notes


def test_tool_tiny_p95_does_not_produce_absurd_tail_note():
    # 测试数据里 p95=1ms、max=39s，会算出"39077 倍"这种没意义的判词
    notes = _judge_tools(tool_base(latency_ms={"p50": 1.0, "p95": 1.0, "p99": 2.0, "max": 39077}))
    assert not any("长尾" in n for n in notes), notes


async def test_tool_metrics_keeps_none(monkeypatch):
    """没数据的分位数必须原样 None，不能变成 0（和检索指标同一条纪律）。"""
    async def fake_overall(db, user_id, hours):
        return {"total": 1, "p50": None, "p95": None, "p99": None, "max_latency": None,
                "ok_count": 1, "empty_count": 0, "degraded_count": 0, "denied_count": 0,
                "avg_result_chars": None, "max_result_chars": None}

    async def fake_by_name(db, user_id, hours):
        return [{"tool": "search_notes", "total": 1, "p50": None, "p95": None,
                 "ok_count": 1, "empty_count": 0, "degraded_count": 0, "denied_count": 0,
                 "avg_result_chars": None}]

    monkeypatch.setattr(metrics_service.trace_repo, "aggregate_tool_metrics", fake_overall)
    monkeypatch.setattr(metrics_service.trace_repo, "aggregate_tool_by_name", fake_by_name)

    m = await tool_metrics(None, 1, 24)
    assert m["total_calls"] == 1
    assert m["latency_ms"]["p50"] is None
    assert m["result_chars"]["avg"] is None
    assert m["by_tool"][0]["tool"] == "search_notes"
    assert m["by_tool"][0]["p95"] is None
