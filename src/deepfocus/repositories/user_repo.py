from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.user import User


async def get_by_username(db: AsyncSession, username: str) -> User | None:
    result = await db.execute(select(User).where(User.username == username))
    return result.scalar_one_or_none()


async def create(db: AsyncSession, username: str, password_hash: str) -> User:
    """建账号。刷新后返回，调用方就能拿到自增 id。

    不在这里 commit：事务边界由 service 决定（和 space_repo 一致）。
    """
    user = User(username=username, password_hash=password_hash)
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user
