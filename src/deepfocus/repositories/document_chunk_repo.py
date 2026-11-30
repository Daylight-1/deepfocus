from collections.abc import Sequence

from sqlalchemy import Row, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.document import Document
from deepfocus.models.document_chunk import DocumentChunk


async def sample_for_quiz(
    db: AsyncSession,
    user_id: int,
    space_id: int,
    subject_id: int | None,
    topic: str = "",
    limit: int = 12,
) -> Sequence[DocumentChunk]:
    """随机抽若干 chunk 当出题材料（按科目/关键词过滤）。

    `topic` 没匹配到时不返回空，回退随机 —— 宁可出"没聚焦"的题，也别让用户看出题失败。
    """
    base = select(DocumentChunk).where(
        DocumentChunk.user_id == user_id, DocumentChunk.space_id == space_id
    )
    if subject_id is not None:
        # chunk 没有 document_id：靠 (user_id, space_id, source_name) 关联文档
        base = base.join(
            Document,
            (Document.user_id == DocumentChunk.user_id)
            & (Document.space_id == DocumentChunk.space_id)
            & (Document.source_name == DocumentChunk.source_name),
        ).where(Document.subject_id == subject_id)

    if topic.strip():
        # 转义 LIKE 通配符：用户说"关于 50% 的题"时，% 不能当通配符
        kw = (
            topic.strip()[:60]
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        like = f"%{kw}%"
        rows = list(
            (
                await db.execute(
                    base.where(
                        (DocumentChunk.content.ilike(like, escape="\\"))
                        | (DocumentChunk.heading.ilike(like, escape="\\"))
                    )
                    .order_by(func.random())
                    .limit(limit)
                )
            ).scalars().all()
        )
        if rows:
            return rows

    stmt = base.order_by(func.random()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


async def delete_by_source(
    db: AsyncSession, user_id: int, space_id: int, source_name: str
) -> None:
    """在当前事务中删除某空间里某来源文档的全部分块。

    ⚠️ 必须带 space_id：同名文件可以存在于不同空间，只按 source_name 删会把别的科目一起删掉。
    """
    await db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.user_id == user_id,
            DocumentChunk.space_id == space_id,
            DocumentChunk.source_name == source_name,
        )
    )


async def insert_many(
    db: AsyncSession, chunks: Sequence[DocumentChunk]
) -> None:
    """批量添加并 flush 分块，不提交调用方的事务。"""
    db.add_all(chunks)
    await db.flush()

async def search_by_vector(
        db: AsyncSession, user_id: int, qvec: list[float], limit: int,
        space_id: int | None = None,
) -> Sequence[Row]:
    """按余弦距离取最近的 limit 条（距离越小越像）。只查，不过滤、不打分。"""
    distance = DocumentChunk.embedding.cosine_distance(qvec)
    stmt = (
        select(
            DocumentChunk.id,
            DocumentChunk.user_id,
            DocumentChunk.source_name,
            DocumentChunk.chunk_index,
            DocumentChunk.heading,
            DocumentChunk.content,
            (1-distance).label("score"),
        )
        .where(DocumentChunk.user_id == user_id)
        .order_by(distance)
        .limit(limit)
    )
    if space_id is not None:
        # ⭐ 空间是记忆边界：跨空间的块一律不召回
        stmt = stmt.where(DocumentChunk.space_id == space_id)
    result = await db.execute(stmt)
    return result.all()


async def get_by_id(
    db: AsyncSession, user_id: int, chunk_id: int, space_id: int | None = None
) -> Row | None:
    """按 id 取单个分块。

    ⚠️ **必须带 `user_id`**：只按 id 取等于给了跨租户读取的口子 ——
    模型只要编一个别人的 chunk_id（或者用户自己拿到过别人的），
    就能把别的用户的笔记内容展开进上下文。这条过滤不是性能优化，是隔离线。
    """
    row = (
        await db.execute(
            select(
                DocumentChunk.id,
                DocumentChunk.source_name,
                DocumentChunk.chunk_index,
                DocumentChunk.heading,
                DocumentChunk.content,
            ).where(
                DocumentChunk.id == chunk_id,
                DocumentChunk.user_id == user_id,
            )
        )
    ).first()
    return row
