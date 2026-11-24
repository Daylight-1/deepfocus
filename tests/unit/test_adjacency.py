"""连贯性指标 adjacency_rate 的纯函数测试（不连库）。

定义：把块按 (文档, 序号) 排好后，相邻两块是不是「同一篇且序号连续」。
分母是相邻位置数 (n-1)，所以长序列不会被扣分。
"""

from scripts.eval.check_retrieval import adjacency_rate


def blk(chunk_id: int, source: str, index: int | None) -> dict:
    return {"chunk_id": chunk_id, "source_name": source, "chunk_index": index,
            "heading": "", "content": "x", "score": 0.5}


def test_single_chunk_has_no_pairs():
    # 0 或 1 个块没有"相邻位置"，N/A 不能当 0 算
    assert adjacency_rate([]) is None
    assert adjacency_rate([blk(1, "a.md", 1)]) is None


def test_contiguous_sequence_scores_one():
    # 3,4,5 是连续的一整段 —— 必须 1.0（块对法会错判成 2/3）
    chunks = [blk(1, "a.md", 3), blk(2, "a.md", 4), blk(3, "a.md", 5)]
    assert adjacency_rate(chunks) == 1.0


def test_order_in_input_does_not_matter():
    a = [blk(1, "a.md", 5), blk(2, "a.md", 3), blk(3, "a.md", 4)]
    assert adjacency_rate(a) == 1.0


def test_different_docs_never_adjacent():
    chunks = [blk(1, "a.md", 3), blk(2, "b.md", 4)]
    assert adjacency_rate(chunks) == 0.0


def test_gap_is_not_contiguous():
    # 序号差 2 是断档
    chunks = [blk(1, "a.md", 3), blk(2, "a.md", 5)]
    assert adjacency_rate(chunks) == 0.0


def test_mixed_fragments():
    # a.md 1,2 连续(1 条链) + b.md 7 + c.md 9 → 3 个相邻位置里只有 1 个连续
    chunks = [blk(1, "a.md", 1), blk(2, "a.md", 2), blk(3, "b.md", 7), blk(4, "c.md", 9)]
    assert adjacency_rate(chunks) == round(1 / 3, 4)


def test_missing_index_falls_back_to_zero():
    # 缺 idx 不该崩，按 0 参与排序；a.md:0 → a.md:3 差 3 不算连续
    chunks = [blk(1, "a.md", None), blk(2, "a.md", 3)]
    assert adjacency_rate(chunks) == 0.0
