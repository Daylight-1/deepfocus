"""记忆类工具：把「记住」和「回忆」暴露给模型。

为什么拆成两个"记住"工具（而不是一个带 scope 参数的）：
    作用域**不能由模型自由填**——它会把某个空间的结论写成全局偏好，或者反过来。
    工具名就是作用域：`remember_space` 只写当前空间，`remember_global` 只写全局，
    模型选工具 = 选作用域，但填不出别的值。
"""

from __future__ import annotations

import logging
import time

from deepfocus.core.exceptions import DbUnavailable, ToolArgsInvalid
from deepfocus.repositories import memory_repo
from deepfocus.services.agent.toolbox.base import BaseTools, _degraded, _ok
from deepfocus.services.memory import remember as remember_memory

logger = logging.getLogger(__name__)


class MemoryTools(BaseTools):
    """全局/空间两层记忆的读写（会话层由系统在结束时自动提炼，不给模型写）。"""

    async def _write(
        self, *, scope: str, content: str, kind: str, started: float, tool: str
    ) -> dict:
        if not (content or "").strip():
            result = _degraded(ToolArgsInvalid("记忆内容不能为空"))
            await self._trace(tool, {"content": content}, result, started)
            return result
        denied = await self._deny_if_read_only(
            tool, {"content": content, "scope": scope}, started
        )
        if denied:
            return denied
        try:
            async with self._session() as db:
                out = await remember_memory(
                    db,
                    user_id=self._user_id,
                    scope=scope,
                    kind=kind,
                    content=content,
                    space_id=self._space_id if scope == "space" else None,
                )
                await db.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s 写入失败", tool, exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace(tool, {"content": content}, result, started)
            return result

        result = _ok(
            action=out["action"],
            memory_id=out["id"],
            scope=scope,
            hint="已经记住了。不用在回答里复述这条记忆，除非用户问起。",
        )
        await self._trace(tool, {"content": content}, result, started)
        return result

    async def remember_space(
        self, content: str, kind: str = "fact"
    ) -> dict:
        """把一条结论记到**当前学习空间**（换到别的空间就看不到）。"""
        started = time.perf_counter()
        return await self._write(
            scope="space", content=content, kind=kind, started=started, tool="remember_space"
        )

    async def remember_global(self, content: str, kind: str = "preference") -> dict:
        """把一条**跨空间的**事实/偏好记到全局（身份、长期目标、表达偏好）。"""
        started = time.perf_counter()
        return await self._write(
            scope="global", content=content, kind=kind, started=started, tool="remember_global"
        )

    async def recall_memory(self, limit: int = 10) -> dict:
        """看现在有哪些记忆（当前空间 + 全局），用于"你还记得我说过什么吗"。"""
        started = time.perf_counter()
        limit = max(1, min(int(limit), 20))
        try:
            async with self._session() as db:
                rows = await memory_repo.list_recent(
                    db,
                    user_id=self._user_id,
                    scope="global",
                    limit=limit,
                )
                space_rows = (
                    await memory_repo.list_recent(
                        db,
                        user_id=self._user_id,
                        scope="space",
                        space_id=self._space_id,
                        limit=limit,
                    )
                    if self._space_id is not None
                    else []
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("recall_memory 读取失败", exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("recall_memory", {"limit": limit}, result, started)
            return result

        items = [
            {"id": m.id, "scope": "global", "kind": m.kind, "content": m.content}
            for m in rows
        ] + [
            {"id": m.id, "scope": "space", "kind": m.kind, "content": m.content}
            for m in space_rows
        ]
        result = (
            _ok(count=len(items), memories=items[:limit])
            if items
            else _ok(count=0, memories=[], hint="还没有任何记忆。")
        )
        await self._trace("recall_memory", {"limit": limit}, result, started)
        return result