"""错题聚类与重练顺序（纯函数，不连库不调模型）。

为什么单独测这一层：`cluster_mistakes` 是"哪个知识点先练"的唯一判据，
它错了用户会照着错的顺序练——而且看起来完全正常（顺序总是有的）。
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from deepfocus.services.agent.toolbox.quiz import (
    CLUSTER_ITEMS_MAX,
    STEM_PREVIEW_CHARS,
    UNTAGGED,
    cluster_mistakes,
)

NOW = datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)


def _mistake(qid, *, mastery=0, wrong=1, due_in_days=None, subject_id=1):
    next_at = None if due_in_days is None else NOW + timedelta(days=due_in_days)
    return SimpleNamespace(
        question_id=qid,
        mastery=mastery,
        wrong_count=wrong,
        next_review_at=next_at,
        subject_id=subject_id,
    )


def _question(qid, *, tags=("B+树",), stem="题干", qtype="single"):
    return SimpleNamespace(
        id=qid, stem=stem, knowledge_tags=list(tags), question_type=qtype
    )


def test_clusters_by_first_tag_and_counts_add_up():
    rows = [
        (_mistake(1), _question(1, tags=["B+树", "索引"])),
        (_mistake(2), _question(2, tags=["B+树"])),
        (_mistake(3), _question(3, tags=["事务"])),
        (_mistake(4), _question(4, tags=[])),          # 没标签 → 未标注
    ]
    out = cluster_mistakes(rows, NOW)

    tags = [c["tag"] for c in out["clusters"]]
    assert set(tags) == {"B+树", "事务", UNTAGGED}
    assert out["total"] == 4, "各簇 count 相加必须等于总题数"
    assert sum(c["count"] for c in out["clusters"]) == out["total"]


def test_secondary_tags_kept_on_item():
    rows = [(_mistake(1), _question(1, tags=["B+树", "索引", "回表"]))]
    item = cluster_mistakes(rows, NOW)["clusters"][0]["items"][0]
    assert item["more_tags"] == ["索引", "回表"]


def test_due_counts_none_and_past():
    """`next_review_at` 为空 = 立即该复习；未来的不算到期。"""
    rows = [
        (_mistake(1, due_in_days=None), _question(1)),
        (_mistake(2, due_in_days=-1), _question(2)),
        (_mistake(3, due_in_days=3), _question(3)),
    ]
    cluster = cluster_mistakes(rows, NOW)["clusters"][0]
    assert cluster["count"] == 3
    assert cluster["due"] == 2


def test_priority_orders_weak_cluster_first():
    """掌握度低 + 错得多 + 到期 → 排第一。"""
    rows = [
        # 强的一簇：都掌握了、不错、没到期
        (_mistake(1, mastery=3, wrong=1, due_in_days=5), _question(1, tags=["事务"])),
        (_mistake(2, mastery=3, wrong=1, due_in_days=5), _question(2, tags=["事务"])),
        # 弱的一簇：掌握度 0、错 4 次、全部到期
        (_mistake(3, mastery=0, wrong=4), _question(3, tags=["B+树"])),
        (_mistake(4, mastery=0, wrong=4), _question(4, tags=["B+树"])),
    ]
    out = cluster_mistakes(rows, NOW)
    assert out["order"][0]["tag"] == "B+树"
    assert out["clusters"][0]["priority"] > out["clusters"][1]["priority"]
    assert "错 8 次" in out["order"][0]["why"]


def test_items_are_capped_and_stems_trimmed():
    long_stem = "很长的题干" * 40
    rows = [(_mistake(i), _question(i, stem=long_stem)) for i in range(12)]
    cluster = cluster_mistakes(rows, NOW)["clusters"][0]

    assert cluster["count"] == 12
    assert len(cluster["items"]) == CLUSTER_ITEMS_MAX
    assert all(len(it["stem"]) <= STEM_PREVIEW_CHARS for it in cluster["items"])


def test_limit_applies_before_grouping():
    rows = [(_mistake(i), _question(i, tags=["A"] if i < 2 else ["B"])) for i in range(6)]
    out = cluster_mistakes(rows, NOW, limit=2)
    assert out["total"] == 2
    assert [c["tag"] for c in out["clusters"]] == ["A"]


def test_next_review_at_serialized_as_iso():
    rows = [(_mistake(1, due_in_days=-1), _question(1))]
    item = cluster_mistakes(rows, NOW)["clusters"][0]["items"][0]
    assert isinstance(item["next_review_at"], str)
    assert item["next_review_at"].startswith("2026-12-07")


def test_empty_rows_gives_empty_structure():
    out = cluster_mistakes([], NOW)
    assert out == {"total": 0, "clusters": [], "order": []}