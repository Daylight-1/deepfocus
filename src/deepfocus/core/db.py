from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from deepfocus.core.config import get_settings

engine=create_async_engine(
    get_settings().database_url,
    pool_pre_ping=True,  # 检查连接是否有效
    pool_recycle=3600,  # 3600秒后回收连接
)

SessionLocal=async_sessionmaker(engine,expire_on_commit=False)

async def get_db():
    async with SessionLocal() as session:
        yield session
