from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import get_db
from deepfocus.deps import get_current_user_id
from deepfocus.schemas.memory import MemoryOut, MemoryUpdateIn
from deepfocus.services.memory import manage

router = APIRouter()


@router.get("", response_model=list[MemoryOut])
async def list_memories(
    scope: str | None = None,
    space_id: int | None = None,
    conversation_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """列记忆。`scope` 可选 global / space / session；给 space 时要带 space_id。

    记忆是用户资产：这里返回的是**原样内容**，前端要展示来源与作用域，
    让人能判断"这条该不该留"。
    """
    return await manage.list_memories(
        db, user_id, scope=scope, space_id=space_id, conversation_id=conversation_id
    )


@router.patch("/{memory_id}", response_model=MemoryOut)
async def update_memory(
    memory_id: int,
    payload: MemoryUpdateIn,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    return await manage.update_memory(
        db, user_id, memory_id, content=payload.content, importance=payload.importance
    )


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(
    memory_id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    return await manage.delete_memory(db, user_id, memory_id)