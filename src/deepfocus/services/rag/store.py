import hashlib

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.config import get_rag_settings
from deepfocus.core.contracts import (
    DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS as EMBEDDING_DIMENSIONS,
)
from deepfocus.core.contracts import (
    DOCUMENT_CHUNK_HEADING_MAX_LENGTH as HEADING_MAX_LEN,
)
from deepfocus.models.document_chunk import DocumentChunk
from deepfocus.repositories import document_chunk_repo, document_repo
from deepfocus.services.rag.splitter import count_tokens


async def ingest_document(
    db: AsyncSession,
    user_id: int,
    space_id: int,
    source_name: str,
    chunks: list[dict],
    vectors: list[list[float]],
    origin_filename: str | None = None,
    raw_text: str | None = None,
    subject_id: int | None = None,
) -> int:
    """原子替换一篇文档的 chunks 和文档行，返回写入条数。

    三件事在同一个事务里：删旧 chunk → 插新 chunk → 更新 df_document。
    任何一步失败都回滚，旧版本仍然可见。chunk_index 按切分结果顺序从 1 开始。

    **事务由调用方管**：这里不开 session、不 begin、不 commit，只 flush。
    路由传自己的 db，离线脚本自己包一层 SessionLocal —— 这样"这次写入能不能
    和别的操作放同一个事务"由调用方决定，而不是被函数写死。

    raw_text 存解析后的完整原文：将来改切分参数时从它重切，不用重新解析 PDF。
    content_hash 也在这里算（sha256 of 原文），上传和离线灌库走同一条路。
    """
    if len(chunks) != len(vectors):
        raise ValueError(
            f"chunk 数量 ({len(chunks)}) 与 embedding 数量 ({len(vectors)}) 不一致"
        )
    if len(source_name) > 255:
        raise ValueError("source_name 超过数据库列长度 255")

    rows: list[DocumentChunk] = []
    total_tokens = 0
    for index, (chunk, vector) in enumerate(zip(chunks, vectors), start=1):
        content = chunk.get("content")
        heading = chunk.get("heading")
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"chunk {index} 的 content 不能为空")
        if heading is not None and (
            not isinstance(heading, str) or len(heading) > HEADING_MAX_LEN
        ):
            raise ValueError(
                f"chunk {index} 的 heading 无效或超过 {HEADING_MAX_LEN} 字"
            )
        if len(vector) != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"chunk {index} 的 embedding 维度为 {len(vector)}，"
                f"期望 {EMBEDDING_DIMENSIONS}"
            )
        tokens = count_tokens(content)
        total_tokens += tokens
        rows.append(
            DocumentChunk(
                user_id=user_id,
                space_id=space_id,
                source_name=source_name,
                chunk_index=index,
                content=content,
                heading=heading,
                embedding=vector,
                token_count=tokens,
            )
        )

    rag_settings = get_rag_settings()

    # ⚠️ 先写 df_document，再写 df_document_chunk：
    # chunk 的复合外键 (user_id, space_id, source_name) 指向 document；
    # 新建笔记时 document 还不存在，先插 chunk 会直接
    # `fk_df_document_chunk_document` 违约（2026-12-01 实测 write_note 新标题必挂）。
    await document_repo.upsert(
        db,
        user_id=user_id,
        space_id=space_id,
        source_name=source_name,
        origin_filename=origin_filename or source_name.rsplit("/", 1)[-1],
        status="done",
        chunk_count=len(rows),
        token_count=total_tokens,
        content_hash=(
            hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            if raw_text
            else None
        ),
        raw_text=raw_text,
        subject_id=subject_id,
    )

    await document_chunk_repo.delete_by_source(db, user_id, space_id, source_name)
    for start in range(0, len(rows), rag_settings.db_insert_batch_size):
        await document_chunk_repo.insert_many(
            db, rows[start : start + rag_settings.db_insert_batch_size]
        )

    return len(rows)
