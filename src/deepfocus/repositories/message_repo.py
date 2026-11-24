from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models import Message


async def list_messages_by_conversation(db:AsyncSession,conversation_id):
    """获取会话历史消息"""
    stmt=select(Message).where(Message.conversation_id==conversation_id).order_by(Message.id.asc())
    result=await db.execute(stmt)
    return result.scalars().all()

async def create(
    db: AsyncSession,
    conversation_id,
    role,
    content,
    interrupted: bool = False,
    kind: str = "chat",
    sources: list[dict] | None = None,
):
    """创建消息"""
    message = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        kind=kind,
        interrupted=interrupted,
        sources=sources,
    )
    db.add(message)
    await db.flush()
    await db.refresh(message)
    return message
