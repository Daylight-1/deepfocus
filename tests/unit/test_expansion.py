"""按节回填的纯函数测试（不连库）。"""

from scripts.eval.check_retrieval import pick_backfill_candidates


def sibling(chunk_id: int, chunk_index: int) -> dict:
    return {
        "chunk_id": chunk_id,
        "chunk_index": chunk_index,
        "source_name": "Agent/知识点章节/14_持久化.md",
        "heading": "14 持久化 > 七、实操踩的四个坑",
        "content": "x",
        "score": None,
    }


def test_nearer_siblings_come_first():
    hit = {"chunk_index": 10}
    siblings = [sibling(3, 13), sibling(2, 9), sibling(1, 8)]

    picked = pick_backfill_candidates(hit, siblings, set(), per_hit_cap=3)

    assert [item["chunk_index"] for item in picked] == [9, 8, 13]


def test_per_hit_cap_truncates():
    hit = {"chunk_index": 10}
    siblings = [sibling(1, 9), sibling(2, 8), sibling(3, 12)]

    picked = pick_backfill_candidates(hit, siblings, set(), per_hit_cap=2)

    assert [item["chunk_index"] for item in picked] == [9, 8]


def test_present_ids_are_skipped():
    hit = {"chunk_index": 10}
    siblings = [sibling(1, 9), sibling(2, 8), sibling(3, 12)]

    picked = pick_backfill_candidates(hit, siblings, {1}, per_hit_cap=2)

    assert [item["chunk_index"] for item in picked] == [8, 12]


def test_empty_siblings_returns_empty():
    hit = {"chunk_index": 10}

    assert pick_backfill_candidates(hit, [], set(), per_hit_cap=3) == []


def test_zero_cap_returns_empty():
    hit = {"chunk_index": 10}
    siblings = [sibling(1, 9)]

    assert pick_backfill_candidates(hit, siblings, set(), per_hit_cap=0) == []
