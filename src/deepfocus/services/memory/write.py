"""记忆写入：`remember` 的唯一实现。

流程（对齐 Mem0 的 ADD/UPDATE/SUPERSEDE/NOOP，但简化为两态）：
    1. 规范化内容（去空白、截断到 200 字）
    2. 同作用域内找"同一条事实"：
       - 有 embedding → 向量相似度 ≥ 0.92 视为同一条 → UPDATE 内容（保留原 id）
       - 没 embedding → 内容完全相同 → NOOP
    3. 否则 INSERT 一条 active
为什么不做 candidate / 待确认（用户 2026-11-26 定）：通用 agent 都是自动存，
多一步确认会让"记忆"变成没人维护的表单。
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.repositories import memory_repo
from deepfocus.services.memory.schema import CONTENT_MAX_CHARS, SIMILAR_THRESHOLD

logger = logging.getLogger(__name__)


def _normalize(content: str) -> str:
    text = " ".join((content or "").split()).strip()
    if not text:
        raise ValueError("记忆内容不能为空")
    return text[:CONTENT_MAX_CHARS]


async def remember(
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
) -> dict:
    """写一条记忆（同作用域内自动去重/更新）。返回 {id, action}。

    `action` 有三种：`added`（新增）/ `updated`（同一条事实被改写）/ `skipped`（完全重复）。
    """
    if scope not in ("global", "space", "session"):
        raise ValueError(f"非法 scope：{scope}")
    if scope == "space" and space_id is None:
        raise ValueError("scope=space 必须带 space_id")
    if scope == "session" and conversation_id is None:
        raise ValueError("scope=session 必须带 conversation_id")

    text = _normalize(content)

    # ① 找同一条事实
    if embedding is not None:
        similar = await memory_repo.find_similar(
            db,
            user_id=user_id,
            scope=scope,
            qvec=embedding,
            space_id=space_id,
            conversation_id=conversation_id,
            limit=1,
        )
        if similar:
            old, score = similar[0]
            if score >= SIMILAR_THRESHOLD:
                if old.content == text:
                    return {"id": old.id, "action": "skipped"}
                await memory_repo.update_content(db, old.id, text, embedding=embedding)
                return {"id": old.id, "action": "updated"}
    else:
        # 没有向量时只能做"完全重复"判断（够用：模型重复说同一句话很常见）
        same = await memory_repo.list_recent(
            db,
            user_id=user_id,
            scope=scope,
            space_id=space_id,
            conversation_id=conversation_id,
            limit=50,
        )
        for item in same:
            if item.content == text:
                return {"id": item.id, "action": "skipped"}

    memory = await memory_repo.create(
        db,
        user_id=user_id,
        scope=scope,
        space_id=space_id,
        conversation_id=conversation_id,
        kind=kind,
        content=text,
        embedding=embedding,
        source_refs=source_refs,
        importance=max(1, min(int(importance), 5)),
    )
    return {"id": memory.id, "action": "added"}


async def recall(
    db: AsyncSession,
    *,
    user_id: int,
    scope: str,
    space_id: int | None = None,
    conversation_id: int | None = None,
    limit: int = 10,
) -> list[dict]:
    """按作用域取最近的记忆（注入/工具共用；不做向量检索，先保证可用）。"""
    rows = await memory_repo.list_recent(
        db,
        user_id=user_id,
        scope=scope,
        space_id=space_id,
        conversation_id=conversation_id,
        limit=limit,
    )
    return [
        {
            "id": m.id,
            "scope": m.scope,
            "kind": m.kind,
            "content": m.content,
            "importance": m.importance,
            "observed_at": m.observed_at.isoformat() if m.observed_at else None,
        }
        for m in rows
    ]