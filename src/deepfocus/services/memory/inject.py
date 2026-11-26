"""记忆注入：把三层记忆编译成一段 system prompt 片段。

设计约束：
  - **agent/ 不碰 DB**：这段文本由 service 层（chat_stream）编好，塞进 `AgentContext.memory_block`，
    节点只负责拼字符串；
  - 预算按层切（global/space/session 各自的条数与字符上限），超了按 importance 顺序截断；
  - 每层都有标题，让模型知道"这条来自哪个作用域"，避免把某空间的结论当成全局事实。
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.repositories import memory_repo
from deepfocus.services.memory.schema import (
    GLOBAL_CHARS,
    GLOBAL_LIMIT,
    SESSION_CHARS,
    SESSION_LIMIT,
    SPACE_CHARS,
    SPACE_LIMIT,
)

logger = logging.getLogger(__name__)

TITLES = {
    "global": "【全局记忆】（跨空间有效，不要和某个空间的结论混在一起）",
    "space": "【本空间记忆】（只对当前学习空间有效）",
    "session": "【本次对话的记忆】",
}


def render_block(layers: dict[str, list[str]]) -> str:
    """纯函数：把三层内容渲染成 prompt 片段（单测直接测它，不连库）。"""
    blocks: list[str] = []
    for scope in ("global", "space", "session"):
        lines = [ln.strip() for ln in layers.get(scope, []) if ln and ln.strip()]
        if not lines:
            continue
        limit = {"global": GLOBAL_CHARS, "space": SPACE_CHARS, "session": SESSION_CHARS}[scope]
        picked: list[str] = []
        used = 0
        for line in lines:
            if used + len(line) + 3 > limit:
                break
            picked.append(f"- {line}")
            used += len(line) + 3
        if picked:
            blocks.append(TITLES[scope] + "\n" + "\n".join(picked))
    return "\n\n".join(blocks)


async def build_context(
    db: AsyncSession,
    *,
    user_id: int,
    space_id: int | None = None,
    conversation_id: int | None = None,
) -> str:
    """按作用域各取若干条，编译成注入文本。任何一层查不到就跳过（不报错）。"""
    try:
        global_rows = await memory_repo.list_recent(
            db, user_id=user_id, scope="global", limit=GLOBAL_LIMIT
        )
        space_rows = (
            await memory_repo.list_recent(
                db,
                user_id=user_id,
                scope="space",
                space_id=space_id,
                limit=SPACE_LIMIT,
            )
            if space_id is not None
            else []
        )
        session_rows = (
            await memory_repo.list_recent(
                db,
                user_id=user_id,
                scope="session",
                conversation_id=conversation_id,
                limit=SESSION_LIMIT,
            )
            if conversation_id is not None
            else []
        )
    except Exception:  # noqa: BLE001
        # 记忆是增强项：读不到不能把整轮对话带崩
        logger.warning("读取记忆失败，本轮不注入", exc_info=True)
        return ""

    return render_block(
        {
            "global": [m.content for m in global_rows],
            "space": [m.content for m in space_rows],
            "session": [m.content for m in session_rows],
        }
    )