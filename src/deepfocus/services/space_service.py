from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import SpaceExists, SpaceNotFound
from deepfocus.models import Space
from deepfocus.repositories import space_repo


async def list_spaces(db,user_id):
    return await space_repo.list_by_user(db, user_id)

async def create_space(db:AsyncSession,user_id:int,name:str) ->Space:
    existing = await space_repo.get_by_name(db, user_id, name)
    if existing:
        raise SpaceExists(f"空间 「{name}」 已存在")
    space = await space_repo.create(db, user_id, name)
    await db.commit()
    return space

async def delete_space(db:AsyncSession,user_id:int,space_id:int) -> None:
    space=await space_repo.get_by_id(db, user_id, space_id)
    if not space:
        raise SpaceNotFound(f"空间 「{space_id}」 不存在")
    await space_repo.delete(db, space)
    await db.commit()
    return None

