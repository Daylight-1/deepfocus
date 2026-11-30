"""简答题阅卷（agent 层：只调模型，不碰 DB）。"""

from langchain_core.messages import HumanMessage, SystemMessage

from deepfocus.agent import llm as llm_module
from deepfocus.agent.prompts import SHORT_JUDGE_SYSTEM, SHORT_JUDGE_USER
from deepfocus.schemas.quiz_judgement import RubricVerdict


async def judge_short(payload: dict, student_answer: str, llm=None) -> RubricVerdict:
    """按 rubric 逐点判分；返回结构化的 score / points / feedback。

    `payload` 由 service 从 `df_question.answer` 取，字段：
        stem / reference / rubric[{point, score}] / max_score
    """
    model = llm or llm_module.get_chat_model()
    rubric = payload.get("rubric") or []
    if not rubric:
        raise ValueError("简答题没有 rubric，无法判分")

    rubric_text = "\n".join(
        f"- {p['point']}（{p['score']} 分）" for p in rubric
    )
    user = SHORT_JUDGE_USER.format(
        stem=payload.get("stem") or "",
        reference=payload.get("reference") or "",
        rubric=rubric_text,
        answer=student_answer,
    )
    return await model.with_structured_output(RubricVerdict).ainvoke(
        [SystemMessage(content=SHORT_JUDGE_SYSTEM), HumanMessage(content=user)]
    )