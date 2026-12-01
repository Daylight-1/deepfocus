from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from deepfocus.models.document import Document


async def upsert(
    db: AsyncSession,
    user_id: int,
    space_id: int,
    source_name: str,
    *,
    origin_filename: str | None = None,
    status: str = "done",
    error_message: str | None = None,
    chunk_count: int = 0,
    token_count: int = 0,
    content_hash: str | None = None,
    raw_text: str | None = None,
    subject_id: int | None = None,
) -> None:
    """按 (user_id, space_id, source_name) 写或更新一篇文档。

    用 PG 的 ON CONFLICT 而不是"先查再改"：一次往返，而且并发重复上传同名文件时
    不会撞唯一约束报错，后到的直接覆盖。
    ⚠️ 冲突目标换成了 `uq_df_document_user_space_source` —— 空间维度参与唯一性，
    不同科目下可以各有一份 `笔记.md`。
    raw_text 传 None（比如只想改状态）时**不会**把已有原文覆盖成 NULL，见下面的 update_set 过滤。
    """
    values = {
        "origin_filename": origin_filename,
        "status": status,
        "error_message": error_message,
        "chunk_count": chunk_count,
        "token_count": token_count,
        "content_hash": content_hash,
        "raw_text": raw_text,
        "subject_id": subject_id,
    }
    update_set = {
        k: v
        for k, v in values.items()
        # 这三个是"内容/归属快照"，只在真的带了新值时才覆盖；
        # 否则"只更新状态/只改正文"会把已有原文、哈希、科目清成 NULL
        if not (k in ("raw_text", "content_hash", "subject_id") and v is None)
    }
    stmt = (
        pg_insert(Document)
        .values(user_id=user_id, space_id=space_id, source_name=source_name, **values)
        .on_conflict_do_update(
            constraint="uq_df_document_user_space_source",
            set_={**update_set, "updated_at": func.now()},
        )
    )
    await db.execute(stmt)


async def ids_by_source_names(
    db: AsyncSession, user_id: int, space_id: int, names: set[str] | list[str]
) -> dict[str, int]:
    """source_name → 文档 id（出题落 `source_doc_id` 用）。"""
    if not names:
        return {}
    rows = (
        await db.execute(
            select(Document.id, Document.source_name).where(
                Document.user_id == user_id,
                Document.space_id == space_id,
                Document.source_name.in_(names),
            )
        )
    ).all()
    return {name: did for did, name in rows}


async def get_by_source(
    db: AsyncSession, user_id: int, space_id: int, source_name: str
) -> Document | None:
    """按 (user_id, space_id, source_name) 取一篇文档。"""
    return await db.scalar(
        select(Document).where(
            Document.user_id == user_id,
            Document.space_id == space_id,
            Document.source_name == source_name,
        )
    )


async def get_with_text(
    db: AsyncSession, user_id: int, space_id: int, source_name: str
) -> Document | None:
    """按 source_name 取文档，**并取出 deferred 的 raw_text**（读笔记全文用）。

    `raw_text` 在模型上是 `deferred=True`（列表页不加载它），
    所以这里必须显式 `undefer`，否则访问 `doc.raw_text` 会触发异步懒加载报错。
    """
    stmt = (
        select(Document)
        .where(
            Document.user_id == user_id,
            Document.space_id == space_id,
            Document.source_name == source_name,
        )
        .options(undefer(Document.raw_text))
    )
    return await db.scalar(stmt)


async def count_by_space(db: AsyncSession, user_id: int) -> dict[int, int]:
    """每个空间的文档数（list_spaces 用，一条 group by 拿全）。"""
    stmt = (
        select(Document.space_id, func.count())
        .where(Document.user_id == user_id)
        .group_by(Document.space_id)
    )
    rows = (await db.execute(stmt)).all()
    return {space_id: int(n) for space_id, n in rows}


async def list_by_user(
    db: AsyncSession, user_id: int, space_id: int | None = None
) -> Sequence[Document]:
    """资料库列表：按 source_name 排序，稳定的展示顺序。

    `space_id=None` 时返回全部空间（老调用兼容）；前端空间化之后一律传空间。
    raw_text 在模型上声明了 deferred=True，这条查询不会把它捞出来——
    否则 81 篇 × 几十 KB 的原文会跟着列表一起传给前端。
    """
    stmt = select(Document).where(Document.user_id == user_id)
    if space_id is not None:
        stmt = stmt.where(Document.space_id == space_id)
    stmt = stmt.order_by(Document.source_name)
    result = await db.execute(stmt)
    return result.scalars().all()


async def delete_by_source(
    db: AsyncSession, user_id: int, space_id: int, source_name: str
) -> None:
    """删除文档行（分块由 document_chunk_repo 负责，调用方保证同一事务）。"""
    doc = await db.scalar(
        select(Document).where(
            Document.user_id == user_id,
            Document.space_id == space_id,
            Document.source_name == source_name,
        )
    )
    if doc is not None:
        await db.delete(doc)
        await db.flush()


async def get_by_id_and_user(db, id, user_id) -> Document | None:
    stmt = (
        select(Document)
        .options(undefer(Document.raw_text))
        .where(Document.id == id, Document.user_id == user_id)
    )
    return await db.scalar(stmt)