"""题库：AI 从笔记出题 + 作答判分 + 错题沉淀（2026-11-28）。

设计要点：
  - **出题基于用户自己的笔记**（该科目下的 chunk），不是凭空编 —— 这样"考的是他学过的"；
  - 出题编排在 `agent/subgraphs/quiz/` 的独立子图里（2026-11-30），本文件只做
    采样材料、构造 state、调用子图、落库；
  - 答错才写 `df_mistake`；再答对则掌握度 +1（0→3 封顶），答错归 0。
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import datetime, timezone
from fractions import Fraction

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.agent.subgraphs.quiz import QuizContext, quiz_graph
from deepfocus.agent.subgraphs.quiz.judge import judge_calc, judge_short
from deepfocus.core.exceptions import (
    InsufficientMaterial,
    MistakeNotFound,
    QuestionNotFound,
    ToolArgsInvalid,
)
from deepfocus.repositories import (
    attempt_repo,
    document_chunk_repo,
    document_repo,
    mistake_repo,
    question_repo,
)
from deepfocus.schemas.quiz_generation import MAX_QUESTIONS

# 间隔复习：答对后按掌握度延长（参考 408-quiz 的 1/3/7/14/30/60 天）
REVIEW_INTERVALS = [1, 3, 7, 14, 30, 60]
SHORT_PASS_RATIO = 0.8   # 简答得分率 ≥80% 算"答对"（掌握度 +1），否则进错题本


async def generate_questions(
    db: AsyncSession,
    user_id: int,
    space_id: int,
    subject_id: int | None = None,
    count: int = 5,
    topic: str = "",
    types: list[str] | None = None,
    llm=None,
    memory_block: str = "",
) -> list:
    """生成并落库 N 道题。材料不足时抛 `InsufficientMaterial`（路由转 400）。

    编排在 `agent/subgraphs/quiz`：service 只负责采样材料 / 构造 state / 落库，
    图里不碰 DB。
    """
    count = max(1, min(int(count), MAX_QUESTIONS))
    chunks = await document_chunk_repo.sample_for_quiz(
        db, user_id, space_id, subject_id, topic=topic
    )
    if not chunks:
        raise InsufficientMaterial("这个科目还没有资料，先上传/写点笔记再出题")

    materials = [
        {
            "index": i,
            "source_name": c.source_name,
            "heading": c.heading or "",
            "content": c.content or "",
        }
        for i, c in enumerate(chunks)
    ]
    tag_vocab = [
        t["tag"]
        for t in await question_repo.aggregate_tags(
            db, user_id, space_id=space_id, subject_id=subject_id, limit=30
        )
    ]

    # 按题型均分总数；除不尽的余数给前面的题型（1 道题时默认单选）
    wanted = [t for t in (types or ["single"]) if t] or ["single"]
    counts = {
        t: count // len(wanted) + (1 if i < count % len(wanted) else 0)
        for i, t in enumerate(wanted)
    }
    counts = {t: n for t, n in counts.items() if n > 0}
    wanted = list(counts)

    result = await quiz_graph.ainvoke(
        {
            "materials": materials,
            "types": wanted,
            "counts": counts,
            "tag_vocab": tag_vocab,
            "topic": topic,
            "tasks": [],
            "drafts": [],
            "questions": [],
            "errors": [],
        },
        context=QuizContext(llm=llm, memory_block=memory_block),
    )

    items = result.get("questions") or []
    if not items:
        reason = "；".join(result.get("errors") or []) or "模型没有产出可用题目"
        raise InsufficientMaterial(f"出题失败：{reason}"[:300])

    # source_name → 文档 id（chunk 上只有名字，出题要记"出自哪篇"给它 id）
    doc_id_by_name = await document_repo.ids_by_source_names(
        db, user_id, space_id, {m["source_name"] for m in materials}
    )

    rows: list[dict] = []
    for item in items:
        idx = int(item.get("source") or 0)
        src = materials[idx] if 0 <= idx < len(materials) else materials[0]
        raw_index = item.get("answer_index")
        answer_index = int(raw_index) if raw_index is not None else None
        rows.append(
            {
                "user_id": user_id,
                "space_id": space_id,
                "subject_id": subject_id,
                "question_type": item.get("type") or "single",
                "stem": (item.get("stem") or "").strip(),
                "options": [str(o).strip() for o in (item.get("options") or [])],
                "answer_index": answer_index,
                "answer": item.get("answer")
                or ({"index": answer_index} if answer_index is not None else {}),
                "knowledge_tags": list(item.get("tags") or []),
                "explanation": (item.get("explanation") or "").strip(),
                "source_doc_id": doc_id_by_name.get(src["source_name"]),
                "source_heading": (src["heading"] or src["source_name"] or "")[:200],
            }
        )
    saved = await question_repo.create_many(db, rows)
    await db.commit()
    for q in saved:
        await db.refresh(q)
    return saved


async def list_questions(
    db: AsyncSession, user_id: int, space_id: int | None = None, subject_id: int | None = None,
    limit: int = 50, question_type: str | None = None, tag: str | None = None,
) -> list:
    return list(
        await question_repo.list_by_user(
            db, user_id, space_id=space_id, subject_id=subject_id, limit=limit,
            question_type=question_type, tag=tag,
        )
    )


async def list_tags(
    db: AsyncSession, user_id: int, space_id: int | None = None,
    subject_id: int | None = None, limit: int = 50,
) -> list[dict]:
    """题库里出现过的知识点标签 + 题数（给前端筛选器用）。"""
    return await question_repo.aggregate_tags(
        db, user_id, space_id=space_id, subject_id=subject_id, limit=limit
    )


def _correct_index(q) -> int:
    """单选的正确下标：优先读结构化 `answer`，老题回落 `answer_index`。"""
    answer = q.answer or {}
    idx = answer.get("index", q.answer_index)
    return int(idx)


def _norm_fill(text) -> str:
    """填空题答案归一化：全半角、大小写、数学符号、空白。

    不是"把公式算出来"，只是让「9.8 m/s^2」和「9.8m/s²」这种写法能对上。
    """
    s = unicodedata.normalize("NFKC", str(text or "")).strip().lower()
    for a, b in (("−", "-"), ("–", "-"), ("—", "-"), ("×", "*"), ("·", "*"), ("÷", "/")):
        s = s.replace(a, b)
    # 物理/高数里 `m/s^2` 和 `m/s²`（NFKC 后 m/s2）应视为同一种写法
    s = s.replace("^", "")
    return re.sub(r"\s+", "", s)


def _as_number(text: str) -> float | None:
    """把纯数值或分数（1/2）转成 float；不是纯数值就返回 None。"""
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:/[+-]?\d+(?:\.\d+)?)?", text):
        try:
            return float(Fraction(text))
        except (ValueError, ZeroDivisionError):
            return None
    return None


def _fill_match(user, variants: list[str]) -> bool:
    u = _norm_fill(user)
    if not u:
        return False
    for v in variants or []:
        nv = _norm_fill(v)
        if u == nv:
            return True
        a, b = _as_number(u), _as_number(nv)
        if a is not None and b is not None and math.isclose(a, b, rel_tol=1e-3, abs_tol=1e-6):
            return True
    return False


def judge_answer(
    q,
    *,
    choice: int | None = None,
    choices: list[int] | None = None,
    value: bool | None = None,
    text: str | None = None,
    blanks: list[str] | None = None,
) -> dict:
    """纯判分（不写库）：答题接口和"答完讲评"共用同一套口径。"""
    qtype = q.question_type or "single"
    if qtype in ("short", "calc"):
        raise ToolArgsInvalid(f"{qtype} 需要 rubric 异步判分，不能走同步 judge_answer")
    if qtype == "single":
        if choice is None:
            raise ToolArgsInvalid("单选题需要 choice")
        correct = int(choice) == _correct_index(q)
        wrong_answer = str(int(choice))
        answer_index = _correct_index(q)
    elif qtype == "multiple":
        if not choices:
            raise ToolArgsInvalid("多选题需要 choices")
        expected = sorted(int(x) for x in (q.answer or {}).get("indices") or [])
        picked = sorted({int(x) for x in choices})
        correct = picked == expected
        wrong_answer = json.dumps(picked, ensure_ascii=False)
        answer_index = None
    elif qtype == "true_false":
        if value is None:
            raise ToolArgsInvalid("判断题需要 value")
        expected = bool((q.answer or {}).get("value", q.answer_index == 0))
        correct = bool(value) == expected
        wrong_answer = "true" if value else "false"
        answer_index = 0 if expected else 1
    elif qtype == "fill":
        expected = (q.answer or {}).get("blanks") or []
        user = blanks if blanks is not None else ([text] if text is not None else None)
        if user is None:
            raise ToolArgsInvalid("填空题需要 blanks / text")
        if len(user) != len(expected):
            raise ToolArgsInvalid(f"这道题有 {len(expected)} 个空，收到 {len(user)} 个答案")
        correct = all(_fill_match(u, group) for u, group in zip(user, expected))
        wrong_answer = json.dumps([str(x) for x in user], ensure_ascii=False)
        answer_index = None
    else:
        raise ToolArgsInvalid(f"暂不支持的题型：{qtype}")
    return {
        "correct": correct,
        "answer_index": answer_index,
        "wrong_answer": wrong_answer,
        "question_type": qtype,
        "answer": q.answer or ({"index": answer_index} if answer_index is not None else {}),
    }


async def judge_short_question(q, text: str, llm=None) -> dict:
    """简答题：调 agent 的 rubric 阅卷，把结果归一成和客观题一样的 verdict 形状。

    只有得分率 ≥ `SHORT_PASS_RATIO` 才算答对；分数/反馈原样返回给前端。
    """
    answer = q.answer or {}
    rubric = answer.get("rubric") or []
    max_score = int(answer.get("max_score") or sum(int(p.get("score") or 0) for p in rubric))
    if not rubric or max_score <= 0:
        raise ToolArgsInvalid("这道简答题缺少 rubric，无法判分")
    if not (text or "").strip():
        raise ToolArgsInvalid("简答题答案不能为空")

    try:
        verdict = await judge_short(
            {
                "stem": q.stem,
                "reference": answer.get("reference") or "",
                "rubric": rubric,
                "max_score": max_score,
            },
            text.strip(),
            llm=llm,
        )
    except Exception as exc:  # noqa: BLE001
        raise ToolArgsInvalid("简答判分失败，请重试") from exc

    score = max(0, min(int(verdict.score), max_score))
    ratio = score / max_score
    return {
        "correct": ratio >= SHORT_PASS_RATIO,
        "score": score,
        "max_score": max_score,
        "feedback": verdict.feedback or "",
        "points": [p.model_dump() for p in verdict.points],
        "answer_index": None,
        "wrong_answer": json.dumps(
            {"text": text.strip(), "score": score, "max_score": max_score},
            ensure_ascii=False,
        ),
        "question_type": "short",
        "answer": answer,
    }


async def judge_calc_question(q, work: str, final: str, llm=None) -> dict:
    """计算题：SymPy 判最终答案 + rubric 模型判过程。"""
    answer = q.answer or {}
    rubric = answer.get("rubric") or []
    max_score = int(answer.get("max_score") or sum(int(p.get("score") or 0) for p in rubric))
    if not rubric or max_score <= 0:
        raise ToolArgsInvalid("这道计算题缺少 rubric，无法判分")
    if not (work or "").strip() or not (final or "").strip():
        raise ToolArgsInvalid("计算题需要解题过程和最终答案")

    try:
        verdict, final_ok = await judge_calc(
            {
                "stem": q.stem,
                "reference": answer.get("reference") or "",
                "rubric": rubric,
                "max_score": max_score,
                "final_answer": answer.get("final_answer") or "",
            },
            work.strip(),
            final.strip(),
            llm=llm,
        )
    except Exception as exc:  # noqa: BLE001
        raise ToolArgsInvalid("计算题判分失败，请重试") from exc

    score = max(0, min(int(verdict.score), max_score))
    ratio = score / max_score
    return {
        "correct": (final_ok is not False) and ratio >= SHORT_PASS_RATIO,
        "score": score,
        "max_score": max_score,
        "feedback": verdict.feedback or "",
        "points": [p.model_dump() for p in verdict.points],
        "final_ok": final_ok,
        "answer_index": None,
        "wrong_answer": json.dumps(
            {"work": work.strip(), "final": final.strip(),
             "score": score, "max_score": max_score},
            ensure_ascii=False,
        ),
        "question_type": "calc",
        "answer": answer,
    }


async def answer_question(
    db: AsyncSession,
    user_id: int,
    question_id: int,
    *,
    choice: int | None = None,
    choices: list[int] | None = None,
    value: bool | None = None,
    text: str | None = None,
    blanks: list[str] | None = None,
    final: str | None = None,
    llm=None,
) -> dict:
    """判分：单选 choice / 多选 choices（全对才算对）/ 判断 value / 填空 blanks / 简答 text / 计算 text+final。

    答错 → 进错题本（掌握度归 0）；答对且之前错过 → 掌握度 +1（封顶 3）。
    多选/填空**全对才算对**；简答/计算按 rubric 得分率 ≥80% 算对（计算还要求最终答案等价）。
    """
    q = await question_repo.get_by_id(db, user_id, question_id)
    if q is None:
        raise QuestionNotFound("题目不存在")

    qtype = q.question_type or "single"
    if qtype == "short":
        if not text:
            raise ToolArgsInvalid("简答题需要 text")
        verdict = await judge_short_question(q, text, llm=llm)
    elif qtype == "calc":
        if not text or not final:
            raise ToolArgsInvalid("计算题需要 text（过程）和 final（最终答案）")
        verdict = await judge_calc_question(q, text, final, llm=llm)
    else:
        verdict = judge_answer(
            q, choice=choice, choices=choices, value=value, text=text, blanks=blanks
        )
    correct = verdict["correct"]

    now = datetime.now(timezone.utc)

    if correct:
        # 掌握度 +1（封顶 3）；间隔在 repo 的 SQL 里按数组算
        await mistake_repo.mark_correct(
            db, user_id, question_id, now, REVIEW_INTERVALS
        )
    else:
        await mistake_repo.upsert_wrong(
            db,
            user_id=user_id,
            space_id=q.space_id,
            subject_id=q.subject_id,
            question_id=question_id,
            wrong_answer=verdict["wrong_answer"],
            now=now,
        )

    answer_payload = {
        k: v
        for k, v in {
            "choice": choice, "choices": choices, "value": value,
            "text": text, "blanks": blanks, "final": final,
        }.items()
        if v is not None
    }
    attempt = await attempt_repo.create(
        db,
        user_id=user_id,
        space_id=q.space_id,
        subject_id=q.subject_id,
        question_id=question_id,
        answer=answer_payload,
        correct=correct,
        score=verdict.get("score"),
        max_score=verdict.get("max_score"),
        feedback=verdict.get("feedback") or "",
        points=verdict.get("points") or [],
        final_ok=verdict.get("final_ok"),
    )
    await db.commit()

    # 读回当前状态（返回值只用于前端展示"掌握度"，读一次没关系）
    m = await mistake_repo.get_by_question(db, user_id, question_id)
    return {
        "attempt_id": attempt.id,
        "correct": correct,
        "answer_index": verdict["answer_index"],
        "question_type": verdict["question_type"],
        "answer": verdict["answer"],
        "explanation": q.explanation or "",
        "score": verdict.get("score"),
        "max_score": verdict.get("max_score"),
        "feedback": verdict.get("feedback") or "",
        "points": verdict.get("points") or [],
        "final_ok": verdict.get("final_ok"),
        "mastery": int(m.mastery) if m else (0 if not correct else None),
        "wrong_count": int(m.wrong_count) if m else 0,
        "next_review_at": m.next_review_at.isoformat() if m and m.next_review_at else None,
    }


async def list_mistakes(
    db: AsyncSession, user_id: int, space_id: int | None = None,
    subject_id: int | None = None, mastery_max: int | None = None, limit: int = 50,
) -> list[dict]:
    """错题列表（带题面），按掌握度升序、最近答错优先。"""
    rows = await mistake_repo.list_with_questions(
        db, user_id, space_id=space_id, subject_id=subject_id,
        mastery_max=mastery_max, limit=limit,
    )
    return [
        {
            "id": m.id,
            "question_id": q.id,
            "subject_id": m.subject_id,
            "question_type": q.question_type or "single",
            "answer": q.answer,
            "knowledge_tags": list(q.knowledge_tags or []),
            "stem": q.stem,
            "options": q.options,
            "answer_index": q.answer_index,
            "explanation": q.explanation,
            "wrong_answer": m.wrong_answer,
            "wrong_count": m.wrong_count,
            "mastery": m.mastery,
            "last_reviewed_at": m.last_reviewed_at,
        }
        for m, q in rows
    ]


async def list_due(
    db: AsyncSession, user_id: int, space_id: int | None = None,
    subject_id: int | None = None, limit: int = 50,
) -> list[dict]:
    """今天该复习的错题（`next_review_at` 为空或已到点），掌握度低的优先。"""
    now = datetime.now(timezone.utc)
    rows = await mistake_repo.list_due_with_questions(
        db, user_id, now, space_id=space_id, subject_id=subject_id, limit=limit
    )
    return [
        {
            "id": m.id,
            "question_id": q.id,
            "subject_id": m.subject_id,
            "question_type": q.question_type or "single",
            "answer": q.answer,
            "knowledge_tags": list(q.knowledge_tags or []),
            "stem": q.stem,
            "options": q.options,
            "answer_index": q.answer_index,
            "explanation": q.explanation,
            "mastery": m.mastery,
            "wrong_count": m.wrong_count,
            "next_review_at": m.next_review_at,
        }
        for m, q in rows
    ]


async def delete_question(db: AsyncSession, user_id: int, question_id: int) -> None:
    """删一道题（`df_mistake.question_id` 是 ON DELETE CASCADE，错题记录会一起没）。"""
    q = await question_repo.get_by_id(db, user_id, question_id)
    if q is None:
        raise QuestionNotFound("题目不存在")
    await question_repo.delete(db, q)
    await db.commit()


async def delete_mistake(db: AsyncSession, user_id: int, mistake_id: int) -> None:
    """删一条错题记录（**不删题目**：题还在题库里，只是不再进错题本）。

    如果只删题目，题目也会从题库消失 —— 用户想"这道题我会了、别烦我"时应该走这里。
    """
    m = await mistake_repo.get_by_id(db, user_id, mistake_id)
    if m is None:
        raise MistakeNotFound("错题记录不存在")
    await mistake_repo.delete(db, m)
    await db.commit()


async def get_question(db: AsyncSession, user_id: int, question_id: int):
    """取一道题（含答案），给"答完卡片的讲解"这条链路用。"""
    return await question_repo.get_by_id(db, user_id, question_id)
