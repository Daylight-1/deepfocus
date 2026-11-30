"""generate_type 节点：按题型选 schema + 提示词，一次出一批该题型。"""

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.runtime import Runtime

from deepfocus.agent import llm as llm_module
from deepfocus.agent.prompts import (
    QUIZ_CALC_SYSTEM,
    QUIZ_FILL_SYSTEM,
    QUIZ_MULTIPLE_SYSTEM,
    QUIZ_SHORT_SYSTEM,
    QUIZ_SYSTEM,
    QUIZ_TRUE_FALSE_SYSTEM,
    QUIZ_USER,
)
from deepfocus.agent.subgraphs.quiz.options import clean_options
from deepfocus.agent.subgraphs.quiz.state import QuizContext
from deepfocus.agent.subgraphs.quiz.tags import normalize_tags
from deepfocus.schemas.quiz_generation import (
    CalcDraft,
    FillDraft,
    MultipleDraft,
    QuizDraft,
    ShortDraft,
    TrueFalseDraft,
)

# 题型 → (系统提示词, 用户提示词模板, 结构化输出 schema)
# 加题型：在这里登记一项，plan / validate 会跟着认（plan 直接读这个 registry）。
GENERATORS = {
    "single": (QUIZ_SYSTEM, QUIZ_USER, QuizDraft),
    "multiple": (QUIZ_MULTIPLE_SYSTEM, QUIZ_USER, MultipleDraft),
    "true_false": (QUIZ_TRUE_FALSE_SYSTEM, QUIZ_USER, TrueFalseDraft),
    "fill": (QUIZ_FILL_SYSTEM, QUIZ_USER, FillDraft),
    "short": (QUIZ_SHORT_SYSTEM, QUIZ_USER, ShortDraft),
    "calc": (QUIZ_CALC_SYSTEM, QUIZ_USER, CalcDraft),
}

EXCERPT_PER_MATERIAL = 700


def _excerpt(materials: list[dict]) -> str:
    parts = []
    for i, m in enumerate(materials):
        heading = (m.get("heading") or "").strip() or (m.get("source_name") or "")
        parts.append(
            f"【材料 {i}｜{heading}】\n{(m.get('content') or '')[:EXCERPT_PER_MATERIAL]}"
        )
    return "\n\n".join(parts)


def _to_drafts(qtype: str, items: list) -> list[dict]:
    """结构化 item → 统一 draft 形状（answer 按题型不同）。"""
    out: list[dict] = []
    for item in items:
        base = {
            "type": qtype,
            "stem": item.stem.strip(),
            "explanation": item.explanation.strip(),
            "source": int(item.source),
            "tags": normalize_tags(item.tags),
        }
        if qtype == "single":
            base.update({
                "options": clean_options(item.options),
                "answer": {"index": int(item.answer_index)},
                "answer_index": int(item.answer_index),
            })
        elif qtype == "multiple":
            idx = sorted({int(i) for i in item.answer_indices})
            base.update({
                "options": clean_options(item.options),
                "answer": {"indices": idx},
                "answer_index": None,
            })
        elif qtype == "true_false":
            val = bool(item.answer)
            base.update({
                "options": ["正确", "错误"],
                "answer": {"value": val},
                "answer_index": 0 if val else 1,
            })
        elif qtype == "fill":
            blanks = [[str(v).strip() for v in group if str(v).strip()][:4]
                      for group in item.blanks]
            base.update({
                "options": [],
                "answer": {"blanks": blanks},
                "answer_index": None,
            })
        elif qtype == "short":
            rubric = [
                {"point": p.point.strip(), "score": int(p.score)}
                for p in item.rubric
            ]
            base.update({
                "options": [],
                "answer": {
                    "reference": item.reference_answer.strip(),
                    "rubric": rubric,
                    "max_score": sum(p["score"] for p in rubric),
                },
                "answer_index": None,
            })
        elif qtype == "calc":
            rubric = [
                {"point": p.point.strip(), "score": int(p.score)}
                for p in item.rubric
            ]
            base.update({
                "options": [],
                "answer": {
                    "reference": item.reference_answer.strip(),
                    "rubric": rubric,
                    "max_score": sum(p["score"] for p in rubric),
                    "final_answer": item.final_answer.strip(),
                },
                "answer_index": None,
            })
        else:
            raise ValueError(f"未知题型 {qtype}")
        out.append(base)
    return out


async def generate_type(state: dict, runtime: Runtime[QuizContext]) -> dict:
    """worker：只处理一种题型；失败写 errors，不把整张图炸掉。"""
    qtype = state.get("type") or "single"
    if qtype not in GENERATORS:
        return {"drafts": [], "errors": [f"没有 {qtype} 的 generator"]}

    system_tpl, user_tpl, schema = GENERATORS[qtype]
    count = max(1, int(state.get("count") or 1))
    materials = state.get("materials") or []
    if not materials:
        return {"drafts": [], "errors": [f"{qtype}: 没有材料"]}

    model = runtime.context.llm or llm_module.get_chat_model()
    system = system_tpl.format(count=count)

    # 已有标签词表：提示模型“能复用就复用”，减少同义标签爆炸
    tag_vocab = [t for t in (state.get("tag_vocab") or []) if t][:30]
    tag_line = f"\n\n【已有知识点标签，能复用就复用】{', '.join(tag_vocab)}" if tag_vocab else ""
    memory = (runtime.context.memory_block or "").strip()
    memory_line = f"\n\n【用户最近在学】{memory}" if memory else ""

    user = user_tpl.format(excerpt=_excerpt(materials), count=count) + memory_line + tag_line

    try:
        draft = await model.with_structured_output(schema).ainvoke(
            [SystemMessage(content=system), HumanMessage(content=user)]
        )
    except Exception as exc:  # noqa: BLE001 —— 一种题型失败不影响别的题型
        return {"drafts": [], "errors": [f"{qtype}: {type(exc).__name__}: {exc}"]}

    drafts: list[dict] = []
    try:
        drafts = _to_drafts(qtype, draft.questions[:count])
    except Exception as exc:  # noqa: BLE001
        return {"drafts": [], "errors": [f"{qtype}: 结构化结果不合法: {exc}"]}
    return {"drafts": drafts, "errors": []}