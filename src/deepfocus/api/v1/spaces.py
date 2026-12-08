from pathlib import Path

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.api.v1.documents import _read_limited
from deepfocus.core.db import get_db
from deepfocus.core.exceptions import FileTooLarge, SpaceNotFound
from deepfocus.deps import get_current_user_id
from deepfocus.repositories import space_repo
from deepfocus.schemas.conversation import ConversationCreate, ConversationOut
from deepfocus.schemas.document import DocumentListOut, DocumentOut, NoteIn
from deepfocus.schemas.space import SpaceCreate, SpaceOut
from deepfocus.schemas.subject import SubjectCreate, SubjectOut
from deepfocus.services import (
    conversation_service,
    document_service,
    space_service,
    subject_service,
)

router=APIRouter()

@router.get("",response_model=list[SpaceOut])
async def list_spaces(db:AsyncSession=Depends(get_db),user_id:int=Depends(get_current_user_id)):
    return await space_service.list_spaces(db, user_id)

@router.post("",response_model=SpaceOut, status_code=201)
async def create_space(payload:SpaceCreate,db:AsyncSession=Depends(get_db),user_id:int=Depends(get_current_user_id)):
    return await space_service.create_space(db, user_id, payload.name)

@router.delete("/{space_id}",status_code=204)
async def delete_space(space_id:int,db:AsyncSession=Depends(get_db),user_id:int=Depends(get_current_user_id)):
    await space_service.delete_space(db, user_id, space_id)
    return None

@router.get("/{space_id}/conversations",response_model=list[ConversationOut])
async def get_conversations(
    space_id: int,
    subject_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """`subject_id` 给了就只列这个科目的对话（侧栏按科目分组）；不给 = 全部。"""
    return await conversation_service.list_conversations(
        db, user_id, space_id, subject_id=subject_id
    )

@router.post("/{space_id}/conversations",response_model=ConversationOut,status_code=201)
async def create_conversation(
    space_id: int,
    payload: ConversationCreate,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    return await conversation_service.create_conversation(
        db, user_id, space_id, payload.title, subject_id=payload.subject_id
    )


async def _require_space(db: AsyncSession, user_id: int, space_id: int) -> None:
    """空间必须属于当前用户；不存在和不是你的，对外一个 404。"""
    if await space_repo.get_by_id(db, user_id, space_id) is None:
        raise SpaceNotFound(f"空间 {space_id} 不存在")


# ---------------------------------------------------------------- 空间内的资料库
# 空间是记忆边界：上传、写笔记、列表都在空间内；检索也只在这个空间里做。

@router.get("/{space_id}/documents", response_model=DocumentListOut)
async def list_space_documents(
    space_id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    await _require_space(db, user_id, space_id)
    return await document_service.list_documents(db, user_id, space_id=space_id)


@router.post("/{space_id}/documents", status_code=202, response_model=DocumentOut)
async def upload_space_document(
    space_id: int,
    file: UploadFile = File(..., description="要上传的文件"),
    subject_id: int | None = Query(None, description="归到哪个科目；不传 = 未分类"),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """收下文件 → 202 + `pending`；解析/向量化在后台（见 `services/ingest_queue.py`）。"""
    await _require_space(db, user_id, space_id)
    limit = document_service.MAX_UPLOAD_BYTES
    if file.size and file.size > limit:
        raise FileTooLarge(f"文件超过 {limit // 1024 // 1024} MB")
    content = await _read_limited(file, limit)
    doc = await document_service.accept_upload(
        db, user_id, Path(file.filename or "").name, content,
        space_id=space_id, subject_id=subject_id,
    )
    return document_service._document_out(doc)


@router.post("/{space_id}/notes", status_code=201, response_model=DocumentOut)
async def create_space_note(
    space_id: int,
    payload: NoteIn,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """用户手写一篇笔记：标题 + markdown 正文 → 同一套切分/向量化 → 落进这个空间的资料库。

    同标题再写一次是**覆盖**那篇（`source_name = 标题.md`），不是再存一版。
    """
    await _require_space(db, user_id, space_id)
    return await document_service.create_note(
        db, user_id, space_id, payload.title, payload.content, subject_id=payload.subject_id
    )


# ---------------------------------------------------------------- 空间内的科目
# 科目是空间内部的分类：打卡、计划、统计都按它聚合；同一空间内同名唯一。

@router.get("/{space_id}/subjects", response_model=list[SubjectOut])
async def list_subjects(
    space_id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    await _require_space(db, user_id, space_id)
    return await subject_service.list_subjects(db, user_id, space_id)

@router.get("/{space_id}/subjects/overview")
async def subjects_overview(
    space_id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """科目 + 每科条数（侧栏两级列表用）。未分类以 `id: null` 出现在最后一项。

    ⚠️ 必须放在 `/{space_id}/subjects` **之后**吗？不 —— FastAPI 按声明顺序匹配，
    `/subjects/overview` 比 `/subjects` 更长，不会冲突；但放在这里更直观。
    """
    await _require_space(db, user_id, space_id)
    return await subject_service.overview(db, user_id, space_id)


@router.post("/{space_id}/subjects", status_code=201, response_model=SubjectOut)
async def create_subject(
    space_id: int,
    payload: SubjectCreate,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """新建科目。同名已存在时直接返回已有的（幂等，不报错）。"""
    await _require_space(db, user_id, space_id)
    return await subject_service.create_subject(db, user_id, space_id, payload.name)


@router.delete("/{space_id}/subjects/{subject_id}", status_code=204)
async def delete_subject(
    space_id: int,
    subject_id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    await _require_space(db, user_id, space_id)
    return await subject_service.delete_subject(db, user_id, subject_id)
