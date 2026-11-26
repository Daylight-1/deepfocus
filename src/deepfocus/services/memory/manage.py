"""记忆的用户侧管理（记忆页）：列 / 改 / 删。

和 `write.py` 的分工：
  - `write.remember` 是**写入规则**（去重、冲突），面向 Agent 工具；
  - 本文件只做"用户要看/要改/要删"这三件事，不做提炼。

删除是**软删**（status=deleted）：记忆是用户资产，误删要能查回来；
真要物理清理由后台任务按 policy 做。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import MemoryNotFound
from deepfocus.models.memory import Memory
from deepfocus.repositories import memory_repo


async def list_memories(
    db: AsyncSession,
    user_id: int,
    *,
    scope: str | None = None,
    space_id: int | None = None,
    conversation_id: int | None = None,
    limit: int = 100,
) -> list[Memory]:
    """按作用域列记忆（时间倒序）。scope 为空 = 全部三层。"""
    stmt = select(Memory).where(Memory.user_id == user_id, Memory.status == "active")
    if scope:
        stmt = stmt.where(Memory.scope == scope)
    if space_id is not None:
        # 全局/会话记忆不受空间限制；但 space 层只给当前空间看（否则就是跨空间泄露）
        stmt = stmt.where(
            (Memory.scope != "space") | (Memory.space_id == space_id)
        )
    if scope == "session" and conversation_id is not None:
        stmt = stmt.where(Memory.conversation_id == conversation_id)
    stmt = stmt.order_by(Memory.id.desc()).limit(max(1, min(limit, 300)))
    return list((await db.execute(stmt)).scalars().all())


async def update_memory(
    db: AsyncSession,
    user_id: int,
    memory_id: int,
    *,
    content: str | None = None,
    importance: int | None = None,
) -> Memory:
    memory = await memory_repo.get(db, user_id, memory_id)
    if memory is None or memory.status != "active":
        raise MemoryNotFound(f"记忆 {memory_id} 不存在")
    if content is not None:
        await memory_repo.update_content(db, memory_id, " ".join(content.split())[:200])
    if importance is not None:
        memory.importance = max(1, min(int(importance), 5))
    await db.commit()
    await db.refresh(memory)
    return memory


async def delete_memory(db: AsyncSession, user_id: int, memory_id: int) -> None:
    rows = await memory_repo.soft_delete(db, user_id, memory_id)
    if not rows:
        raise MemoryNotFound(f"记忆 {memory_id} 不存在")
    await db.commit()