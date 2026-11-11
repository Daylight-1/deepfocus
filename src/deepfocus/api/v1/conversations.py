from fastapi import APIRouter
from fastapi import Depends
from deepfocus.core.db import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from deepfocus.deps import get_current_user_id
from deepfocus.schemas.conversation import MessageOut
from deepfocus.services import conversation_service

router=APIRouter()

@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
async def get_conversation_messages(conversation_id: int, db: AsyncSession = Depends(get_db), user_id: int = Depends(get_current_user_id)):
    messages = await conversation_service.list_messages(db, user_id,conversation_id)
    return messages
