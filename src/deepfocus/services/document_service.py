import tempfile
import uuid
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import DocumentNotFound, FileTooLarge, ParseFailed, UnsupportedFormat
from deepfocus.models import Document
from deepfocus.repositories import document_chunk_repo, document_repo
from deepfocus.services.rag import SUPPORTED_SUFFIXES, ingest_text, parse_file
from deepfocus.services.space_service import ensure_default_space

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 和 docs/API.md §4.11 保持一致


async def list_documents(db: AsyncSession, user_id: int, space_id: int | None = None):
    docs = await document_repo.list_by_user(db, user_id, space_id=space_id)
    return {
        "documents": docs,
        "summary": {
            "documents": len(docs),
            "chunks": sum(doc.chunk_count for doc in docs),
            "tokens": sum(doc.token_count for doc in docs),
        },
    }


async def upload_documents(
    db: AsyncSession,
    user_id: int,
    filename: str,
    content: bytes,
    space_id: int | None = None,
) -> Document:
    """上传一个文件 → 解析 → 切分 → 向量化 → 入库，返回文档行。

    业务错误一律抛 DomainError 子类，由全局处理器转成
    {error: {code, message, request_id}}，路由层不用 try/except。
    """
    if len(content) > MAX_UPLOAD_BYTES:
        raise FileTooLarge(f"文件超过 {MAX_UPLOAD_BYTES // 1024 // 1024} MB")

    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise UnsupportedFormat(f"不支持的格式：{suffix or '（无扩展名）'}")

    # 落临时文件再解析：parse_file 只收 Path，且 markitdown 靠后缀选解析器
    temp = Path(tempfile.gettempdir()) / f"upload_{uuid.uuid4().hex}{suffix}"
    temp.write_bytes(content)
    try:
        text = parse_file(temp)
    finally:
        temp.unlink(missing_ok=True)  # 解析失败也要删，否则临时文件越堆越多

    if not text.strip():
        raise ParseFailed("解析不出文字，可能是扫描版 PDF")

    space = await ensure_default_space(db, user_id) if space_id is None else None
    sid = space_id or space.id
    doc, _ = await ingest_text(
        db, user_id, sid, filename, text, origin_filename=filename
    )
    await db.commit()
    return doc


async def create_note(
    db: AsyncSession, user_id: int, space_id: int, title: str, content: str
) -> Document:
    """用户手写一篇笔记 → 走和上传同一条链路（切分 + 向量化 + 落库）。

    `source_name` 用「标题.md」：同标题再写一次就是**覆盖**那篇（幂等），
    用户心智是"我改的是这篇笔记"，不是"又多了第 10 版"。
    """
    title = (title or "").strip()
    if not title:
        raise ParseFailed("标题不能为空")
    if not (content or "").strip():
        raise ParseFailed("笔记内容不能为空")

    source_name = f"{title[:200]}.md"
    doc, _ = await ingest_text(
        db, user_id, space_id, source_name, content, origin_filename=source_name
    )
    await db.commit()
    return doc


async def get_document(db: AsyncSession, user_id: int, id: int):
    doc=await document_repo.get_by_id_and_user(db, id, user_id)
    if not doc:
        raise DocumentNotFound("文档不存在")
    return doc


async def delete_document(db: AsyncSession,user_id: int,id:int):
    doc=await get_document(db,user_id,id)
    await document_chunk_repo.delete_by_source(db,user_id,doc.space_id,doc.source_name)
    await document_repo.delete_by_source(db,user_id,doc.space_id,doc.source_name)
    await db.commit()
    return None


