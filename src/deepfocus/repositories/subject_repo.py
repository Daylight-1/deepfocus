"""科目仓储：只做单表读写，不 commit。"""

from collections.abc import Sequence

from sqlalchemy import delete as sql_delete
from sqlalchemy import select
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