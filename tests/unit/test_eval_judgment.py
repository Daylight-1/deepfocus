"""锁住评测判定口径

这些函数是纯的：不连库、不调模型、跑一次 1ms。
它们锁的正是「让指标可信」的那几条规则 —— 谁改回去，测试立刻红。
"""

from scripts.eval.check_retrieval import anchor_hit, doc_rank_value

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
