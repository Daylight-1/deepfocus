from collections.abc import Sequence

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.document_chunk import DocumentChunk


async def delete_by_source(
    db: AsyncSession, user_id: int, source_name: str
) -> None:
    """在当前事务中删除某用户来源文档的全部分块。"""
    await db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.user_id == user_id,
            DocumentChunk.source_name == source_name,
        )
    )


async def insert_many(
    db: AsyncSession, chunks: Sequence[DocumentChunk]
) -> None:
    """批量添加并 flush 分块，不提交调用方的事务。"""
    db.add_all(chunks)
    await db.flush()
