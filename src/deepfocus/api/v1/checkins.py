from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import get_db
from deepfocus.deps import get_current_user_id
from deepfocus.schemas.checkin import CheckinCreate, CheckinListOut, CheckinOut
from deepfocus.services import checkin_service

router=APIRouter()

@router.post("", response_model=CheckinOut, status_code=201)
async def create_checkin(
    payload: CheckinCreate,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    return await checkin_service.create_checkin(
        db,
        user_id,
        payload.date,
        payload.subject,
        payload.duration_minutes,
        payload.mood,
        payload.note,
        space_id=payload.space_id,
    )

@router.get("", response_model=CheckinListOut)
async def list_checkins(
    days: int = Query(7, ge=1, le=365),
    space_id: int | None = Query(None, description="只看某个空间的打卡；不传=全部"),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    return await checkin_service.get_checkins(db, user_id, days, space_id=space_id)
