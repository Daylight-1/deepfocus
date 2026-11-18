from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models import Trace


async def create(
    db: AsyncSession, *, user_id: int, kind: str,
    query: str | None, payload: dict, latency_ms: int | None = None,
) -> None:
    db.add(Trace(user_id=user_id, kind=kind, query=query, payload=payload, latency_ms=latency_ms))
    await db.flush()
