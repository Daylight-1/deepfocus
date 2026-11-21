"""锁住评测判定口径

这些函数是纯的：不连库、不调模型、跑一次 1ms。
它们锁的正是「让指标可信」的那几条规则 —— 谁改回去，测试立刻红。
"""

from scripts.eval.check_retrieval import (
    anchor_hit,
    any_evidence_rank,
    doc_rank_value,
    evidence_hits,
)

TOP_K = 4


def chunk(source: str, heading: str = "", content: str = "") -> dict:
    return {
        "chunk_id": 1,
        "source_name": source,
        "heading": heading,
        "content": content or heading,
        "score": 0.7,
    }


def test_multi_doc_all_required():
    """rag-031：问「两者区别」需要两篇笔记，只进一篇必须算 miss

    旧实现是 any()，一篇进来就判命中 —— 这是真金白银的假阳性。
    """
    expect = ["11_递归限制", "10_调用次数上限"]

    only_one = [chunk("LangGraph/11_递归限制.md") for _ in range(4)]
    assert doc_rank_value(only_one, expect) is None, "只命中一篇，必须判 miss"
    assert not (doc_rank_value(only_one, expect) or 99) <= TOP_K

    both = only_one + [chunk("LangGraph/10_调用次数上限.md")]
    rank = doc_rank_value(both, expect)
    assert rank == 5, "两篇都进来时，rank 取最后满足的位置"
    assert not rank <= TOP_K, "第 5 名已经出了 top-4，仍然算 miss"


def test_single_doc_hit():
    """单文档题不能被 all() 改坏 —— all 和 any 在只有一个条件时结果相同"""
    chunks = [chunk("a.md"), chunk("b.md")]
    assert doc_rank_value(chunks, ["b.md"]) == 2
    assert doc_rank_value(chunks, ["c.md"]) is None
    assert doc_rank_value(chunks, []) is None


def test_anchor_scope_chunk_vs_section():
    """标题命中不等于答案命中 —— 这是 rag-025 那类假阳性的根"""
    heading = "14 持久化 > 七、实操踩的四个坑"
    c = chunk("14.md", heading=heading, content=heading + "  **框架不会往里写。**")

    # 锚点只在标题里：chunk 模式剥掉标题后必须判不命中
    assert anchor_hit(c, "实操踩的四个坑", "chunk", heading) is False
    # 标成 section 才允许标题命中（rag-002 问"几个坑"，答案本来就在标题里）
    assert anchor_hit(c, "实操踩的四个坑", "section", heading) is True
    # 正文里的锚点，chunk 模式命中
    assert anchor_hit(c, "框架不会往里写", "chunk", heading) is True


def test_section_must_match_expected_heading():
    """section 模式不是"哪块都算"，必须落在期望的那一节"""
    other = chunk("14.md", heading="别的节", content="别的节 实操踩的四个坑")
    assert anchor_hit(other, "实操踩的四个坑", "section", "七、实操踩的四个坑") is False


def _coverage(ranks: list[int | None]) -> float:
    """测试用：命中数 / 证据总数。"""
    return sum(r is not None for r in ranks) / len(ranks)


def _all_hit(ranks: list[int | None]) -> int:
    """测试用：全部命中记 1，否则记 0。"""
    return int(all(r is not None for r in ranks))


def test_evidence_single_hit_matches_recall():
    """单证据题：coverage 必须等于 recall，all_hit 也必须等于 recall。"""
    evidences = [{"anchor": "alpha"}]
    chunks = [chunk("a.md", content="alpha")]
    ranks = evidence_hits(chunks, evidences, 4)

    assert ranks == [1]
    recall = int(any(r is not None for r in ranks))
    assert _coverage(ranks) == recall == 1
    assert _all_hit(ranks) == 1


def test_evidence_partial_coverage():
    """4 条证据命中 2 条：coverage=0.5，all_hit=0。"""
    evidences = [{"anchor": f"alpha{i}"} for i in range(4)]
    chunks = [chunk("a.md", content="alpha0"), chunk("a.md", content="alpha1")]
    ranks = evidence_hits(chunks, evidences, 4)

    assert ranks == [1, 2, None, None]
    assert _coverage(ranks) == 0.5
    assert _all_hit(ranks) == 0


def test_evidence_all_hit():
    """4 条证据全命中：coverage=1.0，all_hit=1。"""
    evidences = [{"anchor": f"alpha{i}"} for i in range(4)]
    chunks = [chunk("a.md", content=f"alpha{i}") for i in range(4)]
    ranks = evidence_hits(chunks, evidences, 4)

    assert ranks == [1, 2, 3, 4]
    assert _coverage(ranks) == 1.0
    assert _all_hit(ranks) == 1


def test_evidence_no_hit():
    """4 条证据全没命中：coverage=0，all_hit=0。"""
    evidences = [{"anchor": f"alpha{i}"} for i in range(4)]
    chunks = [chunk("a.md", content="nothing")]
    ranks = evidence_hits(chunks, evidences, 4)

    assert ranks == [None, None, None, None]
    assert _coverage(ranks) == 0.0
    assert _all_hit(ranks) == 0


def test_evidence_k_boundary():
    """同一批 chunk：k=4 时第 5 名不算，k=6 时才算。"""
    evidences = [{"anchor": "alpha"}]
    chunks = [chunk("a.md", content="x") for _ in range(4)]
    chunks.append(chunk("b.md", content="alpha"))

    assert evidence_hits(chunks, evidences, 4) == [None]
    assert evidence_hits(chunks, evidences, 6) == [5]


def test_evidence_section_scope_passthrough():
    """evidence_hits 必须把 anchor_scope / expected_heading 原样传给 anchor_hit。"""
    evidences = [
        {
            "anchor": "实操踩的四个坑",
            "anchor_scope": "section",
            "expected_heading": "14 持久化 > 七、实操踩的四个坑",
        }
    ]
    chunks = [
        chunk(
            "14.md",
            heading="14 持久化 > 七、实操踩的四个坑",
            content="正文里没有锚点",
        )
    ]

    assert evidence_hits(chunks, evidences, 4) == [1]


def test_evidence_empty():
    """没有证据时返回空列表，不能除零。"""
    assert evidence_hits([], [], 4) == []


def test_any_evidence_first_miss_second_hit():
    """P1 口径：第 1 条证据没进前 4、第 2 条进了 → 仍算 chunk 级命中

    旧实现只读 expected_chunks[0]，这种情况会被判 miss（假阴）。
    """
    chunks = [
        chunk("a.md", heading="A", content="A 这里没有答案"),
        chunk("b.md", heading="B", content="B 第二条证据在这里"),
    ]
    evidences = [
        {"anchor": "根本不存在的一句话", "anchor_scope": "chunk"},
        {"anchor": "第二条证据在这里", "anchor_scope": "chunk"},
    ]
    assert evidence_hits(chunks, evidences, 4) == [None, 2]
    assert any_evidence_rank(chunks, evidences, 4) == 2
    assert any_evidence_rank(chunks, evidences, 1) is None


def test_any_evidence_all_miss_returns_none():
    """一条都没中要返回 None，不能返回 0（0 会被当成"排第 0 名"）"""
    chunks = [chunk("a.md", heading="A", content="A 无关内容")]
    evidences = [{"anchor": "不存在的锚点", "anchor_scope": "chunk"}]
    assert any_evidence_rank(chunks, evidences, 4) is None


def test_negative_tier_stratification():
    """跨领域 / 域内没写 必须分开统计，不能混成一个 100%"""
    neg = [
        {"negative_tier": "cross_domain", "failure_reason": None},
        {"negative_tier": "cross_domain", "failure_reason": "all_irrelevant"},
        {"negative_tier": "in_domain", "failure_reason": "all_irrelevant"},
        {"negative_tier": "in_domain", "failure_reason": "all_irrelevant"},
    ]
    cross = [r for r in neg if r["negative_tier"] == "cross_domain"]
    inner = [r for r in neg if r["negative_tier"] == "in_domain"]
    assert sum(1 for r in cross if r["failure_reason"] is None) == 1
    assert sum(1 for r in inner if r["failure_reason"] is None) == 0, "域内一条都没挡住，这才是真实水平"
