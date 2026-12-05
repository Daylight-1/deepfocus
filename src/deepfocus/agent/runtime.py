from __future__ import annotations

import json

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool

from deepfocus.agent.graph import build_graph
from deepfocus.core.config import get_settings


class Runtime:
    def __init__(self):
        self.pool: AsyncConnectionPool | None = None
        self.checkpointer: AsyncPostgresSaver | None = None
        self.graph = None
        self._graphs: dict[tuple, object] = {}

    def graph_for(self, tools=None):
        """按工具 schema 缓存图；MCP proxy tools 不在闭包里持有 token。"""
        if not tools:
            return self.graph
        key = tuple(
            sorted(
                (
                    t.name,
                    getattr(t, "description", "") or "",
                    json.dumps(getattr(t, "args", {}) or {}, sort_keys=True, default=str),
                )
                for t in tools
            )
        )
        if key not in self._graphs:
            self._graphs[key] = build_graph(self.checkpointer, tools)
        return self._graphs[key]

    async def start(self):
        dsn = str(get_settings().database_url).replace("postgresql+asyncpg://", "postgresql://")
        self.pool = AsyncConnectionPool(dsn,open=False,kwargs={"autocommit":True})
        await self.pool.open()
        self.checkpointer = AsyncPostgresSaver(self.pool)
        await self.checkpointer.setup()
        self.graph = build_graph(self.checkpointer)

    async def stop(self):
        if self.pool is not None:
            await self.pool.close()

runtime = Runtime()

