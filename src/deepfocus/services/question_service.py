"""题库：AI 从笔记出题 + 作答判分 + 错题沉淀（2026-11-28）。

设计要点：
  - **出题基于用户自己的笔记**（该科目下的 chunk），不是凭空编 —— 这样"考的是他学过的"；
  - 出题用结构化输出（`QuizDraft`），字段固定，前端不用解析自由文本；
  - 答错才写 `df_mistake`；再答对则掌握度 +1（0→3 封顶），答错归 0。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import text, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.document import Document
from deepfocus.models.document_chunk import DocumentChunk
from deepfocus.agent.prompts import QUIZ_SYSTEM, QUIZ_USER
from deepfocus.core.exceptions import InsufficientMaterial, MistakeNotFound, QuestionNotFound
from deepfocus.models.question import Mistake, Question

logger = logging.getLogger(__name__)

MAX_QUESTIONS = 10
# 间隔复习：答对后按掌握度延长（参考 408-quiz 的 1/3/7/14/30/60 天）
REVIEW_INTERVALS = [1, 3, 7, 14, 30, 60]
EXCERPT_PER_CHUNK = 700     # 每段给模型看多少字（太长会挤爆上下文）


class QuizItem(BaseModel):
    stem: str = Field(max_length=400, description="题干，一句话问清")
    options: list[str] = Field(min_length=4, max_length=4, description="4 个选项，长度接近")
    answer_index: int = Field(ge=0, le=3, description="正确选项下标（0~3）")
    explanation: str = Field(default="", max_length=300, description="为什么选它，一到两句")
    source: int = Field(default=0, ge=0, description="出自第几段材料（从 0 开始）")


class QuizDraft(BaseModel):
    questions: list[QuizItem] = Field(min_length=1, max_length=MAX_QUESTIONS)


def _excerpt(chunks: list[DocumentChunk]) -> str:
    parts = []
    for i, c in enumerate(chunks):
        heading = (c.heading or "").strip() or c.source_name
        parts.append(f"【材料 {i}｜{heading}】\n{(c.content or '')[:EXCERPT_PER_CHUNK]}")
    return "\n\n".join(parts)


async def _sample_chunks(
    db: AsyncSession,
    user_id: int,
    space_id: int,
    subject_id: int | None,
    topic: str = "",
    limit: int = 12,
) -> list[DocumentChunk]:
    """取该科目（或整个空间）的若干 chunk 当出题材料。

    `topic` 非空时按关键词过滤（题干/小节标题里含它），**过滤后为空就回退随机** ——
    宁可出"没聚焦到"的题，也别让用户看到"出题失败"。
    """
    base = select(DocumentChunk).where(
        DocumentChunk.user_id == user_id, DocumentChunk.space_id == space_id
    )
    if subject_id is not None:
        # chunk 没有 document_id：它靠 (user_id, space_id, source_name) 关联文档
        base = base.join(
            Document,
            (Document.user_id == DocumentChunk.user_id)
            & (Document.space_id == DocumentChunk.space_id)
            & (Document.source_name == DocumentChunk.source_name),
        ).where(Document.subject_id == subject_id)

    if topic.strip():
        # 转义 LIKE 通配符：用户说"关于 50% 的题"时，% 不能当通配符（reviewer #12）
        kw = (
            topic.strip()[:60]
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        like = f"%{kw}%"
        filtered = await db.execute(
            base.where(
                (DocumentChunk.content.ilike(like, escape="\\"))
                | (DocumentChunk.heading.ilike(like, escape="\\"))
            )
            .order_by(func.random())
            .limit(limit)
        )
        rows = list(filtered.scalars().all())
        if rows:
            return rows
        logger.info("出题 topic 没匹配到素材，回退随机：%s", topic)

    stmt = base.order_by(func.random()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


async def generate_questions(
    db: AsyncSession,
    user_id: int,
    space_id: int,
    subject_id: int | None = None,
    count: int = 5,
    topic: str = "",
    llm=None,
) -> list[Question]:
    """生成并落库 N 道题。材料不足时抛 `ValueError`（路由转 400）。"""
    count = max(1, min(int(count), MAX_QUESTIONS))
    chunks = await _sample_chunks(db, user_id, space_id, subject_id, topic=topic)
    if not chunks:
        raise InsufficientMaterial("这个科目还没有资料，先上传/写点笔记再出题")

    if llm is None:
        from deepfocus.agent.llm import get_chat_model

        llm = get_chat_model()

    system = QUIZ_SYSTEM.format(count=count)
    user = QUIZ_USER.format(excerpt=_excerpt(chunks), count=count)
    draft = await llm.with_structured_output(QuizDraft).ainvoke(
        [SystemMessage(content=system), HumanMessage(content=user)]
    )

    # source_name → 文档 id（chunk 上只有名字，出题要记"出自哪篇"给它 id）
    names = {c.source_name for c in chunks}
    doc_rows = (
        await db.execute(
            select(Document.id, Document.source_name).where(
                Document.user_id == user_id,
                Document.space_id == space_id,
                Document.source_name.in_(names),
            )
        )
    ).all()
    doc_id_by_name = {name: did for did, name in doc_rows}

    saved: list[Question] = []
    for item in draft.questions[:count]:
        src = chunks[item.source] if 0 <= item.source < len(chunks) else chunks[0]
        q = Question(
            user_id=user_id,
            space_id=space_id,
            subject_id=subject_id,
            stem=item.stem.strip(),
            options=[str(o).strip() for o in item.options],
            answer_index=int(item.answer_index),
            explanation=item.explanation.strip(),
            source_doc_id=doc_id_by_name.get(src.source_name),
            source_heading=(src.heading or src.source_name or "")[:200],
        )
        db.add(q)
        saved.append(q)
    await db.commit()
    for q in saved:
        await db.refresh(q)
    return saved


async def list_questions(
    db: AsyncSession, user_id: int, space_id: int | None = None, subject_id: int | None = None,
    limit: int = 50,
) -> list[Question]:
    stmt = select(Question).where(Question.user_id == user_id)
    if space_id is not None:
        stmt = stmt.where(Question.space_id == space_id)
    if subject_id is not None:
        stmt = stmt.where(Question.subject_id == subject_id)
    stmt = stmt.order_by(Question.id.desc()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


async def answer_question(
    db: AsyncSession, user_id: int, question_id: int, choice: int
) -> dict:
    """判分：答错 → 进错题本（掌握度归 0）；答对且之前错过 → 掌握度 +1（封顶 3）。

    ⭐ 2026-11-28 改成**原子写**（reviewer #5）：旧实现是"先 select 再 insert/update"，
    两个并发作答会插两条错题行（错题本重复、wrong_count/mastery 分裂）。
    现在：
      - 答错 → `INSERT ... ON CONFLICT (user_id, question_id) DO UPDATE`
      - 答对 → 一条 `UPDATE`（没记录就影响 0 行，本来也不需要插）
    天数在 SQL 里用 `REVIEW_INTERVALS` 算，避免读-改-写。
    """
    q = await db.scalar(
        select(Question).where(Question.id == question_id, Question.user_id == user_id)
    )
    if q is None:
        raise QuestionNotFound("题目不存在")

    correct = int(choice) == int(q.answer_index)
    now = datetime.now(timezone.utc)
    intervals_sql = "ARRAY[" + ",".join(str(d) for d in REVIEW_INTERVALS) + "]"

    if correct:
        # 掌握度 +1（封顶 3）；间隔按"新的掌握度 + 错误次数"查表（Postgres 数组 1-based）
        await db.execute(
            text(
                f"""
                UPDATE df_mistake
                   SET mastery = LEAST(3, mastery + 1),
                       last_reviewed_at = :now,
                       next_review_at = :now + make_interval(days => (
                           {intervals_sql}[
                               LEAST(LEAST(3, mastery + 1) + wrong_count, :max_idx) + 1
                           ]
                       ))
                 WHERE user_id = :uid AND question_id = :qid
                """
            ),
            {"now": now, "uid": user_id, "qid": question_id,
             "max_idx": len(REVIEW_INTERVALS) - 1},
        )
    else:
        # 答错：没有记录就建一条；已有就计数 +1、掌握度归 0、明天复习
        await db.execute(
            text(
                """
                INSERT INTO df_mistake
                    (user_id, space_id, subject_id, question_id, wrong_answer,
                     wrong_count, mastery, last_reviewed_at, next_review_at, created_at)
                VALUES
                    (:uid, :sid, :subj, :qid, :choice, 1, 0, :now, :now + interval '1 day', :now)
                ON CONFLICT (user_id, question_id) DO UPDATE
                   SET wrong_count = df_mistake.wrong_count + 1,
                       mastery = 0,
                       wrong_answer = EXCLUDED.wrong_answer,
                       last_reviewed_at = EXCLUDED.last_reviewed_at,
                       next_review_at = EXCLUDED.next_review_at
                """
            ),
            {"uid": user_id, "sid": q.space_id, "subj": q.subject_id, "qid": question_id,
             "choice": str(choice), "now": now},
        )

    await db.commit()

    # 读回当前状态（返回值只用于前端展示"掌握度"，读一次没关系）
    m = await db.scalar(
        select(Mistake).where(Mistake.user_id == user_id, Mistake.question_id == question_id)
    )
    return {
        "correct": correct,
        "answer_index": int(q.answer_index),
        "explanation": q.explanation or "",
        "mastery": int(m.mastery) if m else (0 if not correct else None),
        "wrong_count": int(m.wrong_count) if m else 0,
        "next_review_at": m.next_review_at.isoformat() if m and m.next_review_at else None,
    }


async def list_questions(
    db: AsyncSession, user_id: int, space_id: int | None = None, subject_id: int | None = None,
    limit: int = 50,
) -> list[Question]:
    stmt = select(Question).where(Question.user_id == user_id)
    if space_id is not None:
        stmt = stmt.where(Question.space_id == space_id)
    if subject_id is not None:
        stmt = stmt.where(Question.subject_id == subject_id)
    stmt = stmt.order_by(Question.id.desc()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


async def answer_question(
    db: AsyncSession, user_id: int, question_id: int, choice: int
) -> dict:
    """判分：答错 → 进错题本（掌握度归 0）；答对且之前错过 → 掌握度 +1（封顶 3）。"""
    q = await db.scalar(
        select(Question).where(Question.id == question_id, Question.user_id == user_id)
    )
    if q is None:
        raise QuestionNotFound("题目不存在")

    correct = int(choice) == int(q.answer_index)
    now = datetime.now(timezone.utc)
    existing = await db.scalar(
        select(Mistake).where(Mistake.user_id == user_id, Mistake.question_id == question_id)
    )

    if correct:
        if existing is not None:
            existing.mastery = min(3, existing.mastery + 1)
            existing.last_reviewed_at = now
            # 掌握度越高，下次隔得越久（1/3/7/14/30/60 天）
            days = REVIEW_INTERVALS[min(existing.mastery + existing.wrong_count, len(REVIEW_INTERVALS) - 1)]
            existing.next_review_at = now + timedelta(days=days)
    else:
        if existing is None:
            db.add(
                Mistake(
                    user_id=user_id,
                    space_id=q.space_id,
                    subject_id=q.subject_id,
                    question_id=q.id,
                    wrong_answer=str(choice),
                    next_review_at=now + timedelta(days=1),   # 答错：明天再来
                )
            )
        else:
            existing.wrong_count += 1
            existing.mastery = 0
            existing.wrong_answer = str(choice)
            existing.last_reviewed_at = now
            existing.next_review_at = now + timedelta(days=1)

    await db.commit()
    return {
        "correct": correct,
        "answer_index": q.answer_index,
        "explanation": q.explanation,
        "mastery": min(3, existing.mastery + 1) if (correct and existing) else (0 if not correct else None),
    }


async def list_mistakes(
    db: AsyncSession, user_id: int, space_id: int | None = None,
    subject_id: int | None = None, mastery_max: int | None = None, limit: int = 50,
) -> list[dict]:
    """错题列表（带题面），按掌握度升序、最近答错优先。"""
    stmt = (
        select(Mistake, Question)
        .join(Question, Question.id == Mistake.question_id)
        .where(Mistake.user_id == user_id)
    )
    if space_id is not None:
        stmt = stmt.where(Mistake.space_id == space_id)
    if subject_id is not None:
        stmt = stmt.where(Mistake.subject_id == subject_id)
    if mastery_max is not None:
        stmt = stmt.where(Mistake.mastery <= mastery_max)
    stmt = stmt.order_by(Mistake.mastery.asc(), Mistake.created_at.desc()).limit(limit)

    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": m.id,
            "question_id": q.id,
            "subject_id": m.subject_id,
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
    stmt = (
        select(Mistake, Question)
        .join(Question, Question.id == Mistake.question_id)
        .where(
            Mistake.user_id == user_id,
            (Mistake.next_review_at.is_(None)) | (Mistake.next_review_at <= now),
        )
    )
    if space_id is not None:
        stmt = stmt.where(Mistake.space_id == space_id)
    if subject_id is not None:
        stmt = stmt.where(Mistake.subject_id == subject_id)
    stmt = stmt.order_by(Mistake.mastery.asc(), Mistake.next_review_at.asc()).limit(limit)
    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": m.id,
            "question_id": q.id,
            "subject_id": m.subject_id,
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
    q = await db.scalar(
        select(Question).where(Question.id == question_id, Question.user_id == user_id)
    )
    if q is None:
        raise QuestionNotFound("题目不存在")
    await db.delete(q)
    await db.commit()


async def delete_mistake(db: AsyncSession, user_id: int, mistake_id: int) -> None:
    """删一条错题记录（**不删题目**：题还在题库里，只是不再进错题本）。

    如果只删题目，题目也会从题库消失 —— 用户想"这道题我会了、别烦我"时应该走这里。
    """
    m = await db.scalar(
        select(Mistake).where(Mistake.id == mistake_id, Mistake.user_id == user_id)
    )
    if m is None:
        raise MistakeNotFound("错题记录不存在")
    await db.delete(m)
    await db.commit()


async def get_question(db: AsyncSession, user_id: int, question_id: int) -> Question | None:
    """取一道题（含答案），给"答完卡片的讲解"这条链路用。"""
    return await db.scalar(
        select(Question).where(Question.id == question_id, Question.user_id == user_id)
    )
