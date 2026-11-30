"""错题的数据访问层（df_mistake）。

分层规则（ARCH §2）：SQL 在这里，掌握度/间隔的业务规则在 service。
2026-11-30：把 `question_service.py` 里的裸 SQL 和 JOIN 查询搬到这里。
"""

from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.question import Mistake, Question


async def get_by_question(
    db: AsyncSession, user_id: int, question_id: int
) -> Mistake | None:
    return await db.scalar(
        select(Mistake).where(Mistake.user_id == user_id, Mistake.question_id == question_id)
    )


async def get_by_id(db: AsyncSession, user_id: int, mistake_id: int) -> Mistake | None:
    return await db.scalar(
        select(Mistake).where(Mistake.id == mistake_id, Mistake.user_id == user_id)
    )


async def mark_correct(
    db: AsyncSession,
    user_id: int,
    question_id: int,
    now: datetime,
    intervals: list[int],
) -> None:
    """答对：掌握度 +1（封顶 3），按数组查下一次复习时间。

    为什么这里保留裸 SQL（不是懒得写 ORM）：
      - 要一条 UPDATE 里同时算 `least(3, mastery+1)`、数组下标、
        `now + make_interval(days => ...)`；用 ORM 会变成
        `func.least` / `func.make_interval` / `case` 套娃，可读性反而更差；
      - 这是单条原子更新，没有业务分支；
      - 参数全部走绑定变量，不拼字符串。
    答错的 upsert 已经用 ORM 的 `pg_insert(...).on_conflict_do_update()`。
    """
    intervals_sql = "ARRAY[" + ",".join(str(d) for d in intervals) + "]"
    await db.execute(
        text(
            f"""
            UPDATE df_mistake
               SET mastery = LEAST(3, mastery + 1),
                   last_reviewed_at = :now_reviewed,
                   next_review_at = CAST(:now_next AS timestamptz) + make_interval(days => (
                       ({intervals_sql})[
                           LEAST(LEAST(3, mastery + 1) + wrong_count, :max_idx) + 1
                       ]
                   ))
             WHERE user_id = :uid AND question_id = :qid
            """
        ),
        {
            "now_reviewed": now,
            "now_next": now,
            "uid": user_id,
            "qid": question_id,
            "max_idx": len(intervals) - 1,
        },
    )


async def upsert_wrong(
    db: AsyncSession,
    *,
    user_id: int,
    space_id: int,
    subject_id: int | None,
    question_id: int,
    wrong_answer: str,
    now: datetime,
) -> None:
    """答错：没有记录就建，有就计数 +1、掌握度归 0、明天再复习。

    ⭐ 用 ORM 的 `pg_insert(...).on_conflict_do_update()`，不手写 SQL：
    项目里 `document_repo.upsert` 已经是这个写法；冲突目标就是
    `uq_df_mistake_user_question` 对应的 (user_id, question_id)。
    """
    stmt = pg_insert(Mistake).values(
        user_id=user_id,
        space_id=space_id,
        subject_id=subject_id,
        question_id=question_id,
        wrong_answer=wrong_answer,
        wrong_count=1,
        mastery=0,
        last_reviewed_at=now,
        next_review_at=now + timedelta(days=1),
        created_at=now,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["user_id", "question_id"],
        set_={
            "wrong_count": Mistake.wrong_count + 1,
            "mastery": 0,
            "wrong_answer": stmt.excluded.wrong_answer,
            "last_reviewed_at": stmt.excluded.last_reviewed_at,
            "next_review_at": stmt.excluded.next_review_at,
        },
    )
    await db.execute(stmt)


async def list_with_questions(
    db: AsyncSession,
    user_id: int,
    space_id: int | None = None,
    subject_id: int | None = None,
    mastery_max: int | None = None,
    limit: int = 50,
) -> Sequence:
    """错题 + 题面（JOIN df_question），按掌握度升序。"""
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
    return (await db.execute(stmt)).all()


async def list_due_with_questions(
    db: AsyncSession,
    user_id: int,
    now: datetime,
    space_id: int | None = None,
    subject_id: int | None = None,
    limit: int = 50,
) -> Sequence:
    """今天该复习的错题（next_review_at 为空或已到点）。"""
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
    return (await db.execute(stmt)).all()


async def delete(db: AsyncSession, mistake: Mistake) -> None:
    await db.delete(mistake)
    await db.flush()