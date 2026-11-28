"""科目仓储：只做单表读写，不 commit。"""

from collections.abc import Sequence

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.subject import Subject


async def list_by_space(db: AsyncSession, user_id: int, space_id: int) -> Sequence[Subject]:
    stmt = (
        select(Subject)
        .where(Subject.user_id == user_id, Subject.space_id == space_id)
        .order_by(Subject.id)
    )
    return (await db.execute(stmt)).scalars().all()


async def get_by_name(db: AsyncSession, user_id: int, space_id: int, name: str) -> Subject | None:
    return await db.scalar(
        select(Subject).where(
            Subject.user_id == user_id, Subject.space_id == space_id, Subject.name == name
        )
    )


async def get_by_id(db: AsyncSession, user_id: int, subject_id: int) -> Subject | None:
    return await db.scalar(
        select(Subject).where(Subject.id == subject_id, Subject.user_id == user_id)
    )


async def create(db: AsyncSession, user_id: int, space_id: int, name: str) -> Subject:
    subject = Subject(user_id=user_id, space_id=space_id, name=name)
    db.add(subject)
    await db.flush()
    await db.refresh(subject)
    return subject


async def remove(db: AsyncSession, user_id: int, subject_id: int) -> int:
    result = await db.execute(
        sql_delete(Subject).where(Subject.id == subject_id, Subject.user_id == user_id)
    )
    return result.rowcount or 0


async def count_items(db: AsyncSession, user_id: int, space_id: int) -> dict[str, dict[int | None, int]]:
    """一次算出每个科目下有多少对话 / 资料 / 计划（侧栏用）。

    返回 {"conversations": {subject_id: n}, ...}；`None` 键 = 未分类。
    ⚠️ `Conversation` 没有 user_id（它通过 space 归属），所以不能统一按 user_id 过滤。
    """
    from deepfocus.models.conversation import Conversation
    from deepfocus.models.document import Document
    from deepfocus.models.plan import StudyPlan
    from deepfocus.models.question import Question

    async def _group(model, *, by_user: bool, extra=None) -> dict[int | None, int]:
        stmt = select(model.subject_id, func.count()).where(model.space_id == space_id)
        if by_user:
            stmt = stmt.where(model.user_id == user_id)
        if extra is not None:
            stmt = stmt.where(extra)
        stmt = stmt.group_by(model.subject_id)
        rows = (await db.execute(stmt)).all()
        return {sid: int(n) for sid, n in rows}

    return {
        "conversations": await _group(Conversation, by_user=False),
        "documents": await _group(Document, by_user=True),
        # 计划统计**含历史版本**，和计划页列表一致（只算 approved 会让 rail 数字和列表对不上）
        "plans": await _group(StudyPlan, by_user=True),
        "questions": await _group(Question, by_user=True),
    }
