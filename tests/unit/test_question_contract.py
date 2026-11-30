"""题库契约：题型 / 结构化答案 / 知识点标签（2026-11-30）。

守三件事：
  ① 标签归一化：去空白、去重、最多 3 个；
  ② 老题兼容：answer 为空时回落 answer_index；
  ③ QuestionOut 能同时承载老字段（answer_index）和新字段（answer / question_type / tags）。
"""

from types import SimpleNamespace

import pytest

from deepfocus.agent.subgraphs.quiz.tags import normalize_tags
from deepfocus.schemas.conversation import QuizAnswer
from deepfocus.schemas.question import AnswerIn, AnswerOut, QuestionOut
from deepfocus.services.question_service import _correct_index


def test_normalize_tags_dedupes_and_caps():
    tags = [" B+树 ", "B+ 树", "b+树", "索引", "回表", "覆盖索引"]
    assert normalize_tags(tags) == ["B+树", "B+ 树", "索引"], "去重/截断/保留前 3 个"


def test_normalize_tags_handles_empty():
    assert normalize_tags(None) == []
    assert normalize_tags([]) == []
    assert normalize_tags(["", "   "]) == []


def test_normalize_tags_truncates_long_tag():
    out = normalize_tags(["这是一个非常非常非常长的知识点标签超过二十个字"])
    assert len(out) == 1
    assert len(out[0]) == 20


def test_correct_index_prefers_structured_answer():
    q = SimpleNamespace(answer={"index": 1}, answer_index=3)
    assert _correct_index(q) == 1


def test_correct_index_falls_back_to_legacy_answer_index():
    q = SimpleNamespace(answer=None, answer_index=2)
    assert _correct_index(q) == 2


def test_question_out_accepts_legacy_and_new_fields():
    q = SimpleNamespace(
        id=1, subject_id=None, question_type="single", stem="题干",
        options=["A", "B", "C", "D"], answer_index=2, answer={"index": 2},
        knowledge_tags=["B+树", "索引"], explanation="", source_heading="",
    )
    out = QuestionOut.model_validate(q)
    assert out.question_type == "single"
    assert out.answer == {"index": 2}
    assert out.knowledge_tags == ["B+树", "索引"]


def test_answer_out_allows_future_nullable_answer_index():
    out = AnswerOut(correct=True, answer_index=None, question_type="multiple",
                    answer={"indices": [0, 2]}, explanation="", mastery=1)
    assert out.answer_index is None
    assert out.answer == {"indices": [0, 2]}


def test_answer_in_accepts_one_shape_only():
    assert AnswerIn(choices=[0, 2]).choices == [0, 2]
    assert AnswerIn(value=False).value is False
    assert AnswerIn(blanks=["9.8 m/s^2"]).blanks == ["9.8 m/s^2"]
    calc = AnswerIn(text="x=2 代入", final="4")
    assert calc.final == "4"
    with pytest.raises(ValueError):
        AnswerIn(final="4")
    with pytest.raises(ValueError):
        AnswerIn(choice=0, value=True)
    with pytest.raises(ValueError):
        AnswerIn()


def test_quiz_answer_inherits_one_shape_rule():
    assert QuizAnswer(question_id=1, choices=[0, 2]).choices == [0, 2]
    with pytest.raises(ValueError):
        QuizAnswer(question_id=1)