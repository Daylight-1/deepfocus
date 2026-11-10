from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import SpaceExists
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
