from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool

from deepfocus.agent.graph import build_graph
from deepfocus.core.config import get_settings


class Runtime:
    def __init__(self):
        self.pool: AsyncConnectionPool | None = None
        self.checkpointer: AsyncPostgresSaver | None = None
        self.graph = None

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

