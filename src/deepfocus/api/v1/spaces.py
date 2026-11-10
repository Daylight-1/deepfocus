from fastapi import APIRouter
from fastapi import Depends
from deepfocus.core.db import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from deepfocus.deps import get_current_user_id
from deepfocus.schemas.space import SpaceOut, SpaceCreate
from deepfocus.services import space_service

router=APIRouter()

@router.get("",response_model=list[SpaceOut])
async def list_spaces(db:AsyncSession=Depends(get_db),user_id:int=Depends(get_current_user_id)):
    return await space_service.list_spaces(db, user_id)

@router.post("",response_model=SpaceOut, status_code=201)
async def create_space(payload:SpaceCreate,db:AsyncSession=Depends(get_db),user_id:int=Depends(get_current_user_id)):
    return await space_service.create_space(db, user_id, payload.name)

