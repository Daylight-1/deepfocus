"""简答题阅卷（agent 层：只调模型，不碰 DB）。"""

from langchain_core.messages import HumanMessage, SystemMessage

from deepfocus.agent import llm as llm_module
from deepfocus.agent.prompts import (
    CALC_JUDGE_SYSTEM,
    CALC_JUDGE_USER,
    SHORT_JUDGE_SYSTEM,
    SHORT_JUDGE_USER,
)
from deepfocus.agent.subgraphs.quiz.sympy_check import check_equivalent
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


async def judge_calc(
    payload: dict, work: str, final: str, llm=None
) -> tuple[RubricVerdict, bool | None]:
    """计算题：SymPy 先判最终答案，模型再按 rubric 判过程。

    返回 `(verdict, final_ok)`；`final_ok=None` 表示最终答案解析不了（交给模型）。
    """
    model = llm or llm_module.get_chat_model()
    rubric = payload.get("rubric") or []
    if not rubric:
        raise ValueError("计算题没有 rubric，无法判分")

    final_ok = check_equivalent(payload.get("final_answer") or "", final)
    final_check = {True: "等价", False: "不等价", None: "无法解析（按你的判断）"}[final_ok]
    rubric_text = "\n".join(
        f"- {p['point']}（{p['score']} 分）" for p in rubric
    )
    user = CALC_JUDGE_USER.format(
        stem=payload.get("stem") or "",
        final_answer=payload.get("final_answer") or "",
        final_check=final_check,
        reference=payload.get("reference") or "",
        rubric=rubric_text,
        work=work,
        final=final,
    )
    verdict = await model.with_structured_output(RubricVerdict).ainvoke(
        [SystemMessage(content=CALC_JUDGE_SYSTEM), HumanMessage(content=user)]
    )
    return verdict, final_ok