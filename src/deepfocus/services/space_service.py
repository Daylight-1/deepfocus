from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import InvalidInput, SpaceExists, SpaceNotFound
from deepfocus.models import Space
from deepfocus.repositories import space_repo

# 老数据回填 / 没指定空间时的落脚点。用户可以改名，但这里按它找。
DEFAULT_SPACE_NAME = "未分类"


async def ensure_default_space(db: AsyncSession, user_id: int) -> Space:
    """取用户的默认空间（没有就建）。只 flush，不 commit —— 事务归调用方。

    为什么需要它：`space_id` 已经是 NOT NULL，但历史写入点（上传、打卡、计划）还没有
    "选空间"这一步。先统一落到「未分类」，等前端把空间选择做完再逐个改成必填。
    """
    space = await space_repo.get_by_name(db, user_id, DEFAULT_SPACE_NAME)
    if space is None:
        space = await space_repo.create(db, user_id, DEFAULT_SPACE_NAME)
    return space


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
    space = await space_repo.get_by_id(db, user_id, space_id)
    if not space:
        raise SpaceNotFound(f"空间「{space_id}」不存在")
    # 默认空间是"未分类内容"的落点：删了会一次性清空所有没归空间的数据（2026-11-29）
    if space.name == DEFAULT_SPACE_NAME:
        raise InvalidInput(f"「{DEFAULT_SPACE_NAME}」是默认空间，不能删除")
    await space_repo.delete(db, space)
    await db.commit()
    return None

