from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import FileTooLarge
from deepfocus.deps import get_current_user_id, get_db
from deepfocus.schemas.document import (
    DocumentDetailsOut,
    DocumentListOut,
    DocumentOut,
    DocumentUpdate,
)
from deepfocus.services import document_service

router=APIRouter()

_READ_CHUNK = 1024 * 1024  # 每次读 1 MB


async def _read_limited(file: UploadFile, limit: int) -> bytes:
    """分块读取上传内容，累计超过 limit 立刻中止。

    不能直接 `await file.read()`：那是一次性读成 bytes。`file.size` 为 None 时
    （chunked 传输、或客户端不报 Content-Length）就没有任何前置保护，
    传一个 500 MB 的文件直接把内存打满。
    分块读的另一个好处是超限能立刻停，不用把剩下的字节也收完。
    """
    pieces: list[bytes] = []
    total = 0
    while piece := await file.read(_READ_CHUNK):
        total += len(piece)
        if total > limit:
            raise FileTooLarge(f"文件超过 {limit // 1024 // 1024} MB")
        pieces.append(piece)
    return b"".join(pieces)


@router.get("",response_model=DocumentListOut)
async def get_documents(db: AsyncSession=Depends(get_db), user_id: int=Depends(get_current_user_id)):
    return await document_service.list_documents(db, user_id)

@router.post("", status_code=202, response_model=DocumentOut)
async def upload_document(
    file: UploadFile = File(..., description="要上传的文件"),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """收下文件 → 立刻返回 `pending`（2026-12-08 起异步处理）。

    真正的解析/切分/向量化在后台 worker 里跑；前端靠列表里的 `status` 看进度。
    这样 20 MB 的 PDF 不会把请求挂住，也不会因为网关超时把整次上传废掉。
    """
    limit = document_service.MAX_UPLOAD_BYTES
    # 先按声明大小拦一次，正常上传能省掉一次完整读取
    if file.size and file.size > limit:
        raise FileTooLarge(f"文件超过 {limit // 1024 // 1024} MB")
    # 再按实际读取量兜底：file.size 可能是 None，那时只能靠边读边数
    file_content = await _read_limited(file, limit)
    doc = await document_service.accept_upload(
        db, user_id, Path(file.filename or "").name, file_content
    )
    return document_service._document_out(doc)


@router.post("/{id}/retry", status_code=202, response_model=DocumentOut)
async def retry_document(
    id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """把一份 `failed` 的资料重新排队（原文件还在 uploads/ 里）。"""
    doc = await document_service.retry_document(db, user_id, id)
    return document_service._document_out(doc)

@router.get("/{id}", response_model=DocumentDetailsOut)
async def get_document(id: int, db: AsyncSession=Depends(get_db), user_id: int=Depends(get_current_user_id)):
    return await document_service.get_document(db, user_id, id)

@router.patch("/{id}", response_model=DocumentOut)
async def update_document(
    id: int,
    payload: DocumentUpdate,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """改一篇笔记的正文，改完**重新切分+向量化**（不重跑的话检索到的还是旧内容）。"""
    doc = await document_service.update_note_content(db, user_id, id, payload.content)
    return doc


@router.delete("/{id}", status_code=204)
async def delete_document(id: int, db: AsyncSession=Depends(get_db), user_id: int=Depends(get_current_user_id)):
    return await document_service.delete_document(db, user_id, id)

