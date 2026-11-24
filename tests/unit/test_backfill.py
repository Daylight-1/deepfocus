"""按节回填生产版：纯函数测试（不连库）。"""
from deepfocus.services.rag.retrieval import pick_section_siblings, section_prefix


def sib(chunk_id: int, chunk_index: int | None) -> dict:
    return {"chunk_id": chunk_id, "chunk_index": chunk_index,
            "source_name": "a.md", "heading": "A > B", "content": "x"}


def test_prefix_keeps_two_levels():
    assert section_prefix("A > B > C") == "A > B"


def test_prefix_single_level_is_empty():
    # 只有一级时拼 like 会命中整篇 —— 必须返回空串，让调用方退回索引窗口
    assert section_prefix("只有文档标题") == ""
    assert section_prefix(None) == ""


def test_pick_nearest_first_then_smaller_index():
    hit = {"chunk_id": 99, "chunk_index": 10}
    picked = pick_section_siblings(hit, [sib(1, 13), sib(2, 9), sib(3, 8)], set(), 3)
    assert [x["chunk_index"] for x in picked] == [9, 8, 13]


def test_pick_skips_present_and_self():
    hit = {"chunk_id": 100, "chunk_index": 10}
    picked = pick_section_siblings(hit, [sib(100, 10), sib(1, 9), sib(2, 8)], {1}, 2)
    assert [x["chunk_id"] for x in picked] == [2]


def test_pick_puts_missing_index_last():
    hit = {"chunk_id": 99, "chunk_index": 10}
    picked = pick_section_siblings(hit, [sib(1, None), sib(2, 11)], set(), 2)
    assert [x["chunk_id"] for x in picked] == [2, 1]
