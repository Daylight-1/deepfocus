from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import SpaceNotFound, ConversationNotFound
from deepfocus.repositories import conversation_repo, space_repo


async def list_conversations(db:AsyncSession,user_id: int, space_id: int):
    space = await space_repo.get_by_id(db, user_id, space_id)  # ← 关键
    if space is None:
        raise SpaceNotFound(f"空间「{space_id}」不存在")
    return await conversation_repo.list_by_space(db,space_id)

async def create_conversation(db:AsyncSession,user_id:int,space_id:int,title:str):
    space = await space_repo.get_by_id(db, user_id, space_id)  # ← 关键
    if space is None:
        raise SpaceNotFound(f"空间「{space_id}」不存在")
    title = (title or "").strip() or "新对话"
    conversation=await conversation_repo.create(db,space_id,title)
    await db.commit()
    await db.refresh(conversation)
    return conversation

async def list_messages(db:AsyncSession,user_id:int,conversation_id:int):
    conversation = await conversation_repo.get_with_owner(db, user_id, conversation_id)
    if conversation is None:
        raise ConversationNotFound(f"对话「{conversation_id}」不存在")
    return await conversation_repo.list_messages_by_conversation(db,conversation_id)

