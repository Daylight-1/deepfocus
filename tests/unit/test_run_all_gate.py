"""评测回归门禁的纯函数测试（不连库、不跑子进程）。"""

import pytest

from scripts.eval.run_all import compare_metrics


def test_identical_metrics_pass():
    base = {"chunk_recall_at_6": 0.7}
    now = {"chunk_recall_at_6": 0.7}
    tolerances = {"chunk_recall_at_6": 0.02}

    assert compare_metrics(base, now, tolerances) == []


def test_drop_within_tolerance_pass():
    base = {"chunk_recall_at_6": 0.7}
    now = {"chunk_recall_at_6": 0.69}
    tolerances = {"chunk_recall_at_6": 0.02}

    assert compare_metrics(base, now, tolerances) == []


def test_drop_beyond_tolerance_regresses():
    base = {"chunk_recall_at_6": 0.7}
    now = {"chunk_recall_at_6": 0.65}
    tolerances = {"chunk_recall_at_6": 0.02}

    regressions = compare_metrics(base, now, tolerances)

    assert len(regressions) == 1
    item = regressions[0]
    assert item["metric"] == "chunk_recall_at_6"
    assert item["base"] == 0.7
    assert item["now"] == 0.65
    assert item["delta"] == pytest.approx(0.05)


def test_metric_only_in_now_is_not_regression():
    base = {}
    now = {"chunk_recall_at_6": 0.7}
    tolerances = {"chunk_recall_at_6": 0.02}

    assert compare_metrics(base, now, tolerances) == []


def test_metric_only_in_base_is_not_regression():
    base = {"chunk_recall_at_6": 0.7}
    now = {}
    tolerances = {"chunk_recall_at_6": 0.02}

    assert compare_metrics(base, now, tolerances) == []


def test_negative_filter_rate_higher_is_better():
    """过滤率是“挡住了多少”，下降才是退化，不能搞反。"""
    tolerances = {"negative_filter_rate_in_domain": 0.02}

    down = compare_metrics(
        {"negative_filter_rate_in_domain": 0.5},
        {"negative_filter_rate_in_domain": 0.4},
        tolerances,
    )
    up = compare_metrics(
        {"negative_filter_rate_in_domain": 0.5},
        {"negative_filter_rate_in_domain": 0.52},
        tolerances,
    )

    assert len(down) == 1
    assert down[0]["delta"] == pytest.approx(0.1)
    assert up == []
