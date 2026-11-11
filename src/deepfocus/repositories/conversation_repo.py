from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from deepfocus.models import Message, Space
from deepfocus.models.conversation import Conversation

async def list_by_space(db:AsyncSession,space_id):
    """根据空间id获取对话"""
    result = await db.execute(select(Conversation).where(Conversation.space_id == space_id).order_by(Conversation.created_at.desc()))
    return result.scalars().all()

async def create(db:AsyncSession,space_id,title):
    """创建对话"""
    conversation = Conversation(space_id=space_id, title=title)
    db.add(conversation)
    await db.flush()
    return conversation

async def get_with_owner(db:AsyncSession,user_id: int,conversation_id: int):
    """根据用户id获取对话"""
    stmt = (
        select(Conversation)
        .join(Space, Conversation.space_id == Space.id)
        .where(Conversation.id == conversation_id, Space.user_id == user_id)
    )
    return (await db.execute(stmt)).scalar_one_or_none()

async def list_messages_by_conversation(db:AsyncSession,conversation_id):
    """获取会话历史消息"""
    stmt=select(Message).where(Message.conversation_id==conversation_id).order_by(Message.id.asc())
    result=await db.execute(stmt)
    return result.scalars().all()