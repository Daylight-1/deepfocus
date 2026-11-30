"""题库子图：plan / Send 扇出 / generate_type / validate（不连库、不调真模型）。"""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from deepfocus.agent.subgraphs.quiz import QuizContext, quiz_graph
from deepfocus.agent.subgraphs.quiz.judge import judge_calc, judge_short
from deepfocus.agent.subgraphs.quiz.nodes.validate import validate
from deepfocus.agent.subgraphs.quiz.options import clean_options
from deepfocus.agent.subgraphs.quiz.sympy_check import check_equivalent
from deepfocus.agent.nodes.chat_model import _quiz_outline
from deepfocus.schemas.quiz_generation import (
    CalcDraft,
    CalcItem,
    FillDraft,
    FillItem,
    MultipleDraft,
    MultipleItem,
    QuizDraft,
    QuizItem,
    ShortDraft,
    ShortItem,
    TrueFalseDraft,
    TrueFalseItem,
)
from deepfocus.schemas.quiz_judgement import RubricVerdict
from deepfocus.services.question_service import judge_answer


class FakeModel:
    """按传入 schema 返回对应题型的草稿；记录调用次数。"""

    def __init__(self):
        self.calls = 0

    def with_structured_output(self, schema, **kwargs):
        async def ainvoke(messages):
            self.calls += 1
            n = self.calls
            if schema is MultipleDraft:
                return MultipleDraft(questions=[MultipleItem(
                    stem=f"第 {n} 道多选", options=["A", "B", "C", "D"],
                    answer_indices=[0, 2], explanation="测试", source=0, tags=[f"标签{n}"],
                )])
            if schema is TrueFalseDraft:
                return TrueFalseDraft(questions=[TrueFalseItem(
                    stem=f"第 {n} 道判断", answer=n % 2 == 0,
                    explanation="测试", source=0, tags=[f"标签{n}"],
                )])
            if schema is FillDraft:
                return FillDraft(questions=[FillItem(
                    stem=f"第 {n} 道填空 ___", blanks=[["答案", "answer"]],
                    explanation="测试", source=0, tags=[f"标签{n}"],
                )])
            if schema is ShortDraft:
                return ShortDraft(questions=[ShortItem(
                    stem=f"第 {n} 道简答：说明原因",
                    reference_answer="参考", rubric=[{"point": "答到要点", "score": 3}],
                    explanation="测试", source=0, tags=[f"标签{n}"],
                )])
            if schema is CalcDraft:
                return CalcDraft(questions=[CalcItem(
                    stem=f"第 {n} 道计算：求 x**2 在 2 处的值",
                    final_answer="4", reference_answer="x=2 代入得 4",
                    rubric=[{"point": "代入 x=2", "score": 2},
                            {"point": "结果 4", "score": 2}],
                    explanation="测试", source=0, tags=[f"标签{n}"],
                )])
            return QuizDraft(
                questions=[
                    QuizItem(
                        stem=f"第 {n} 道测试题",
                        options=["A", "B", "C", "D"],
                        answer_index=0,
                        explanation="测试",
                        source=0,
                        tags=[f"标签{n}"],
                    )
                ]
            )

        return SimpleNamespace(ainvoke=ainvoke)


def _state(types: list[str], counts: dict[str, int]) -> dict:
    return {
        "materials": [{"index": 0, "source_name": "a.md", "heading": "h", "content": "内容"}],
        "types": types,
        "counts": counts,
        "tag_vocab": ["已有标签"],
        "topic": "",
        "tasks": [],
        "drafts": [],
        "questions": [],
        "errors": [],
    }


async def test_send_fan_out_generates_and_merges():
    """两个 Send worker 各出一题，reducer 合并后 validate 保留两题。"""
    model = FakeModel()
    out = await quiz_graph.ainvoke(
        _state(["single", "single"], {"single": 1}),
        context=QuizContext(llm=model),
    )
    assert model.calls == 2, f"应该发两个 worker，实际 {model.calls}"
    assert len(out["questions"]) == 2
    assert {q["stem"] for q in out["questions"]} == {"第 1 道测试题", "第 2 道测试题"}
    assert out["errors"] == []


async def test_unsupported_type_is_reported_not_crashed():
    out = await quiz_graph.ainvoke(
        _state(["essay"], {"essay": 1}),
        context=QuizContext(llm=FakeModel()),
    )
    assert out["questions"] == []
    assert any("暂不支持的题型" in e for e in out["errors"])


async def test_multiple_and_true_false_types():
    """plan 直接读 GENERATORS registry；多选/判断各发一个 Send。"""
    out = await quiz_graph.ainvoke(
        _state(["multiple", "true_false"], {"multiple": 1, "true_false": 1}),
        context=QuizContext(llm=FakeModel()),
    )
    assert len(out["questions"]) == 2
    types = {q["type"] for q in out["questions"]}
    assert types == {"multiple", "true_false"}
    multi = next(q for q in out["questions"] if q["type"] == "multiple")
    assert multi["answer"] == {"indices": [0, 2]}
    assert multi["answer_index"] is None
    tf = next(q for q in out["questions"] if q["type"] == "true_false")
    assert tf["options"] == ["正确", "错误"]
    assert isinstance(tf["answer"]["value"], bool)


def test_multiple_schema_rejects_all_options_correct():
    with pytest.raises(ValidationError):
        MultipleItem(
            stem="全选题", options=["A", "B", "C", "D"],
            answer_indices=[0, 1, 2, 3],
        )


async def test_fill_type_generation():
    out = await quiz_graph.ainvoke(
        _state(["fill"], {"fill": 1}),
        context=QuizContext(llm=FakeModel()),
    )
    assert len(out["questions"]) == 1
    q = out["questions"][0]
    assert q["type"] == "fill"
    assert q["options"] == []
    assert q["answer"] == {"blanks": [["答案", "answer"]]}
    assert q["answer_index"] is None


def test_fill_schema_requires_matching_holes():
    with pytest.raises(ValidationError):
        FillItem(stem="只有一个空 ___", blanks=[["a"], ["b"]])


def test_judge_fill_normalizes_math_and_units():
    q = SimpleNamespace(
        question_type="fill",
        answer={"blanks": [["9.8 m/s^2"], ["1/2"]]},
        answer_index=None,
    )
    ok = judge_answer(q, blanks=["9.8m/s²", "0.5"])
    bad = judge_answer(q, blanks=["9.8", "0.5"])
    assert ok["correct"] is True
    assert bad["correct"] is False


async def test_short_type_generation():
    out = await quiz_graph.ainvoke(
        _state(["short"], {"short": 1}),
        context=QuizContext(llm=FakeModel()),
    )
    assert len(out["questions"]) == 1
    q = out["questions"][0]
    assert q["type"] == "short"
    assert q["options"] == []
    assert q["answer"]["max_score"] == 3
    assert q["answer"]["rubric"] == [{"point": "答到要点", "score": 3}]
    assert q["answer_index"] is None


async def test_calc_type_generation_and_sympy_check():
    out = await quiz_graph.ainvoke(
        _state(["calc"], {"calc": 1}),
        context=QuizContext(llm=FakeModel()),
    )
    assert len(out["questions"]) == 1
    q = out["questions"][0]
    assert q["type"] == "calc"
    assert q["answer"]["final_answer"] == "4"
    assert q["answer_index"] is None

    assert check_equivalent("4", "4.0") is True
    assert check_equivalent("x**2", "x*x") is True
    assert check_equivalent("1/2", "0.5") is True
    assert check_equivalent("4", "5") is False
    assert check_equivalent("4", "4 m/s") is None
    assert check_equivalent("49;9.8;3", "49;9.80;3") is True
    assert check_equivalent("49;9.8;3", "999") is False


def test_short_schema_rejects_bad_rubric():
    with pytest.raises(ValidationError):
        ShortItem(
            stem="简答", reference_answer="参考",
            rubric=[{"point": "a", "score": 3}] * 4,   # 12 分 > 10
        )


async def test_judge_short_returns_structured_verdict():
    class JudgeModel:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages):
                return RubricVerdict(
                    score=3, max_score=3,
                    points=[{"point": "答到要点", "met": True, "evidence": "答到了"}],
                    feedback="不错",
                )
            return SimpleNamespace(ainvoke=ainvoke)

    verdict = await judge_short(
        {
            "stem": "说明原因", "reference": "参考",
            "rubric": [{"point": "答到要点", "score": 3}], "max_score": 3,
        },
        "答到了",
        llm=JudgeModel(),
    )
    assert verdict.score == 3
    assert verdict.points[0].met is True


async def test_judge_calc_combines_sympy_and_rubric():
    class JudgeModel:
        def with_structured_output(self, schema, **kwargs):
            async def ainvoke(messages):
                return RubricVerdict(
                    score=4, max_score=4,
                    points=[{"point": "代入", "met": True, "evidence": "x=2"}],
                    feedback="正确",
                )
            return SimpleNamespace(ainvoke=ainvoke)

    verdict, final_ok = await judge_calc(
        {
            "stem": "求 x**2 在 2 处的值", "reference": "4",
            "rubric": [{"point": "代入", "score": 2}, {"point": "结果", "score": 2}],
            "max_score": 4, "final_answer": "4",
        },
        "x=2 代入得 4",
        "4",
        llm=JudgeModel(),
    )
    assert final_ok is True
    assert verdict.score == 4


def test_quiz_outline_handles_short():
    fb = {"items": [{
        "stem": "说明原因", "options": [], "question_type": "short",
        "answer": {"reference": "因为 A"}, "user_answer": {"text": "因为 B"},
        "correct": False, "score": 1, "max_score": 3,
        "feedback": "漏了关键点", "explanation": "解析",
    }]}
    text = _quiz_outline(fb)
    assert "简答题" in text
    assert "得分：1/3" in text
    assert "漏了关键点" in text


def test_quiz_outline_handles_calc():
    fb = {"items": [{
        "stem": "求值", "options": [], "question_type": "calc",
        "answer": {"reference": "4", "final_answer": "4"},
        "user_answer": {"text": "过程", "final": "4"},
        "correct": True, "score": 4, "max_score": 4,
        "feedback": "正确", "final_ok": True, "explanation": "解析",
    }]}
    text = _quiz_outline(fb)
    assert "计算题" in text
    assert "最终答案校验：等价" in text


def test_quiz_outline_handles_multiple_and_true_false():
    fb = {
        "items": [
            {
                "stem": "多选", "options": ["A", "B", "C", "D"],
                "question_type": "multiple", "answer": {"indices": [0, 2]},
                "user_answer": {"choices": [1]}, "correct": False, "explanation": "解析",
            },
            {
                "stem": "判断", "options": ["正确", "错误"],
                "question_type": "true_false", "answer": {"value": True},
                "user_answer": {"value": False}, "correct": False, "explanation": "解析",
            },
        ]
    }
    text = _quiz_outline(fb)
    assert "多选题" in text and "判断题" in text
    assert "A. A、C. C" in text
    assert "正确答案：正确" in text


def test_validate_drops_duplicate_and_bad_options():
    state = {
        "drafts": [
            {"type": "single", "stem": "重复题", "options": ["A", "B", "C", "D"],
             "answer": {"index": 0}, "tags": []},
            {"type": "single", "stem": "重复题", "options": ["A", "B", "C", "D"],
             "answer": {"index": 0}, "tags": []},
            {"type": "single", "stem": "选项不够", "options": ["A", "B"],
             "answer": {"index": 0}, "tags": []},
        ]
    }
    out = validate(state)
    assert len(out["questions"]) == 1
    assert any("重复" in e for e in out["errors"])
    assert any("4 个选项" in e for e in out["errors"])


def test_quiz_graph_has_retry_and_pure_cache():
    """LLM 节点可重试；纯计算节点可缓存；工具节点不缓存/不重试。"""
    assert quiz_graph.nodes["generate_type"].retry_policy
    assert quiz_graph.nodes["plan"].cache_policy is not None
    assert quiz_graph.nodes["validate"].cache_policy is not None


def test_clean_options_strips_model_letter_prefix():
    assert clean_options(["A. 0/0 型", "B、∞/∞ 型", "C. 其他", "D"]) == [
        "0/0 型", "∞/∞ 型", "其他", "D",
    ]