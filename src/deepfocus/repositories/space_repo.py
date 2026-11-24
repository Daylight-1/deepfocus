from typing import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.space import Space


async def list_by_user(db: AsyncSession,user_id)-> Sequence[Space]:
    """获取用户所有空间"""
    stmt = select(Space).where(Space.user_id == user_id).order_by(Space.created_at.desc())
    result = await db.execute(stmt)
    return result.scalars().all()

async def get_by_name(db: AsyncSession, user_id: int, name: str) -> Space | None:
    """获取用户指定空间"""
    stmt = select(Space).where(Space.name == name, Space.user_id == user_id)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()

async def create(db: AsyncSession, user_id: int, name: str) -> Space:
    """创建空间"""
    space = Space(name=name, user_id=user_id)
    db.add(space)
    await db.flush()
    await db.refresh(space)
    return space

async def get_by_id(db: AsyncSession, user_id: int, space_id: int) -> Space | None:
    """获取用户id指定空间"""
    stmt = select(Space).where(Space.id == space_id, Space.user_id == user_id)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()

async def delete(db: AsyncSession, space: Space) -> None:
    """删除空间"""
    await db.delete(space)
    await db.flush()
    return None




