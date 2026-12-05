"""笔记标题解析：完整路径 / basename / 唯一后缀。"""

from deepfocus.services.agent.toolbox.notes import NotesTools


def test_full_path_matches():
    sources = ["Agent/知识点章节/15_TodoList（任务规划）.md"]
    assert NotesTools._matching_sources("Agent/知识点章节/15_TodoList（任务规划）", sources) == sources


def test_basename_and_suffix_match():
    sources = ["Agent/知识点章节/15_TodoList（任务规划）.md"]
    assert NotesTools._matching_sources("15_TodoList（任务规划）", sources) == sources
    assert NotesTools._matching_sources("15_TodoList（任务规划）.md", sources) == sources


def test_ambiguous_titles_return_all_candidates():
    sources = ["A/笔记.md", "B/笔记.md"]
    assert NotesTools._matching_sources("笔记", sources) == sources


def test_empty_title_matches_nothing():
    assert NotesTools._matching_sources("   ", ["A/笔记.md"]) == []