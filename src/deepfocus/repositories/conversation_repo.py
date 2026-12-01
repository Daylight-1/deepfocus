import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models import Space
from deepfocus.models.conversation import Conversation


async def list_by_space(db: AsyncSession, space_id: int, subject_id: int | None = None):
    """根据空间 id 获取对话；`subject_id` 给了就按科目过滤（None = 全部）。"""
    stmt = select(Conversation).where(Conversation.space_id == space_id)
    if subject_id is not None:
        stmt = stmt.where(Conversation.subject_id == subject_id)
    result = await db.execute(stmt.order_by(Conversation.created_at.desc()))
    return result.scalars().all()

async def create(db: AsyncSession, space_id: int, title: str, subject_id: int | None = None):
    """创建对话；`subject_id` 为空 = 未分类。"""
    conversation = Conversation(
        space_id=space_id,
        title=title,
        subject_id=subject_id,
        thread_id=uuid.uuid4().hex,
    )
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

async def delete(db:AsyncSession,conversation:Conversation):
    """根据用户id删除对话"""
    await db.delete(conversation)
    await db.flush()
    return None
