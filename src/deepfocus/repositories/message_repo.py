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
    meta: dict | None = None,
):
    """创建消息"""
    message = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        kind=kind,
        interrupted=interrupted,
        sources=sources,
        meta=meta or {},
    )
    db.add(message)
    await db.flush()
    await db.refresh(message)
    return message


async def get_last_assistant(db, conversation_id: int):
    """最后一条 assistant 消息（讲解要追加到它上面，而不是新开一条）。"""
    from sqlalchemy import select

    from deepfocus.models.message import Message

    return await db.scalar(
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.role == "assistant")
        .order_by(Message.id.desc())
        .limit(1)
    )


async def set_meta(db, message_id: int, meta: dict) -> None:
    """整体覆盖消息的 meta（前端附加数据）。"""
    from sqlalchemy import select

    from deepfocus.models.message import Message

    msg = await db.scalar(select(Message).where(Message.id == message_id))
    if msg is not None:
        msg.meta = meta or {}
        await db.commit()


async def find_assistant_with_questions(db, conversation_id: int, question_ids: list):
    """找"卡片里含这些题"的那条 assistant 消息（讲评要写回它）。

    为什么不用"最后一条"：用户可能出完题先聊别的、再回来答题，
    最后一条已经不是卡片那条了（reviewer #2）。
    """
    from sqlalchemy import select

    from deepfocus.models.message import Message

    wanted = {int(x) for x in question_ids if x is not None}
    if not wanted:
        return None
    rows = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.role == "assistant")
        .order_by(Message.id.desc())
        .limit(50)
    )
    for msg in rows.scalars():
        meta = msg.meta or {}
        ids = {int(q.get("id")) for q in (meta.get("quiz") or []) if q.get("id") is not None}
        if ids & wanted:
            return msg
    return None
