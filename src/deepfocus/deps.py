from fastapi import Header, Depends, Path
from sqlalchemy.ext.asyncio import AsyncSession
from deepfocus.schemas import conversation
from deepfocus.models import Conversation

from deepfocus.core.db import get_db
from deepfocus.services import conversation_service

async def get_current_user_id(x_user_id: int = Header()) -> int:
    return x_user_id

async def ensure_conversation_owner(
    conversation_id: int=Path(),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
) -> Conversation:
    conversation=await conversation_service.ensure_owner(db, user_id, conversation_id)
    return conversation

async def prepare_chat(
    conversation_id: int,
    payload: conversation.MessageCreate,                    # ← 依赖也能收请求体
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
) -> str|None:
    return await conversation_service.begin_chat_turn(
        db, user_id, conversation_id, payload.content
    )
