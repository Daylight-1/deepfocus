"""作答记录的数据访问层（df_question_attempt）。

简答题判分要调模型；把本次得分/反馈存下来，聊天讲评按 `attempt_id` 读，
避免一次作答判两遍（一次 /answer、一次 /quiz-followup）。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.question import QuestionAttempt


async def create(
    db: AsyncSession,
    *,
    user_id: int,
    space_id: int,
    subject_id: int | None,
    question_id: int,
    answer: dict,
    correct: bool,
    score: int | None = None,
    max_score: int | None = None,
    feedback: str = "",
    points: list | None = None,
    final_ok: bool | None = None,
) -> QuestionAttempt:
    row = QuestionAttempt(
        user_id=user_id,
        space_id=space_id,
        subject_id=subject_id,
        question_id=question_id,
        answer=answer,
        correct=correct,
        score=score,
        max_score=max_score,
        feedback=feedback,
        points=points or [],
        final_ok=final_ok,
    )
    db.add(row)
    await db.flush()
    return row


async def get_by_id(
    db: AsyncSession, user_id: int, attempt_id: int
) -> QuestionAttempt | None:
    return await db.scalar(
        select(QuestionAttempt).where(
            QuestionAttempt.id == attempt_id,
            QuestionAttempt.user_id == user_id,
        )
    )