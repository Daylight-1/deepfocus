"""记忆的数据访问层：只做 SQL，不 commit、不做业务判断。

⚠️ 所有查询必须带作用域条件（user_id + scope + space_id/conversation_id）：
   记忆是"用户资产"，跨空间读到别人的空间记忆就等于隔离失效。
"""

from collections.abc import Sequence

from sqlalchemy import func, select, update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.memory import Memory


def _scope_filter(stmt, user_id: int, scope: str, space_id: int | None, conversation_id: int | None):
    stmt = stmt.where(
        Memory.user_id == user_id, Memory.scope == scope, Memory.status == "active"
    )
    if scope == "space":
        stmt = stmt.where(Memory.space_id == space_id)
    elif scope == "session":
        stmt = stmt.where(Memory.conversation_id == conversation_id)
    return stmt


async def create(
    db: AsyncSession,
    *,
    user_id: int,
    scope: str,
    kind: str,
    content: str,
    space_id: int | None = None,
    conversation_id: int | None = None,
    embedding: list[float] | None = None,
    source_refs: list | None = None,
    importance: int = 3,
    confidence: float = 0.8,
    supersedes_id: int | None = None,
) -> Memory:
    memory = Memory(
        user_id=user_id,
        scope=scope,
        space_id=space_id,
        conversation_id=conversation_id,
        kind=kind,
        content=content,
        embedding=embedding,
        source_refs=source_refs or [],
        importance=importance,
        confidence=confidence,
        supersedes_id=supersedes_id,
    )
    db.add(memory)
    await db.flush()
    await db.refresh(memory)
    return memory


async def list_recent(
    db: AsyncSession,
    *,
    user_id: int,
    scope: str,
    space_id: int | None = None,
    conversation_id: int | None = None,
    limit: int = 10,
) -> Sequence[Memory]:
    """按 importance 降序 + 时间倒序取（注入用；不需要 embedding）。"""
    stmt = _scope_filter(
        select(Memory), user_id, scope, space_id, conversation_id
    ).order_by(Memory.importance.desc(), Memory.id.desc()).limit(limit)
    return (await db.execute(stmt)).scalars().all()


async def find_similar(
    db: AsyncSession,
    *,
    user_id: int,
    scope: str,
    qvec: list[float],
    space_id: int | None = None,
    conversation_id: int | None = None,
    limit: int = 3,
) -> Sequence[tuple[Memory, float]]:
    """同作用域内找语义相近的旧记忆（冲突判定用）。

    先 scope 过滤、再算距离 —— 顺序反了就会拿别的空间的记忆来判冲突。
    """
    distance = Memory.embedding.cosine_distance(qvec)
    stmt = (
        _scope_filter(select(Memory), user_id, scope, space_id, conversation_id)
        .where(Memory.embedding.is_not(None))
        .add_columns((1 - distance).label("score"))
        .order_by(distance)
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()
    return [(row[0], float(row[1])) for row in rows]


async def supersede(db: AsyncSession, old_id: int, new_id: int) -> None:
    """旧记忆标记为 superseded（保留历史，不物理删除）。"""
    await db.execute(
        sql_update(Memory).where(Memory.id == old_id).values(status="superseded", valid_to=func.now())
    )
    await db.execute(
        sql_update(Memory).where(Memory.id == new_id).values(supersedes_id=old_id)
    )


async def update_content(db: AsyncSession, memory_id: int, content: str, embedding: list[float] | None = None) -> None:
    values = {"content": content}
    if embedding is not None:
        values["embedding"] = embedding
    await db.execute(sql_update(Memory).where(Memory.id == memory_id).values(**values))


async def soft_delete(db: AsyncSession, user_id: int, memory_id: int) -> int:
    result = await db.execute(
        sql_update(Memory)
        .where(Memory.id == memory_id, Memory.user_id == user_id, Memory.status == "active")
        .values(status="deleted")
    )
    return result.rowcount or 0


async def get(db: AsyncSession, user_id: int, memory_id: int) -> Memory | None:
    return await db.scalar(
        select(Memory).where(Memory.id == memory_id, Memory.user_id == user_id)
    )