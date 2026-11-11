from fastapi import APIRouter
from fastapi import Depends
from deepfocus.core.db import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from deepfocus.deps import get_current_user_id
from deepfocus.schemas.conversation import ConversationOut, ConversationCreate
from deepfocus.schemas.space import SpaceOut, SpaceCreate
from deepfocus.services import space_service
from deepfocus.services import conversation_service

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
async def get_conversations(space_id:int,db:AsyncSession=Depends(get_db),user_id:int=Depends(get_current_user_id)):
    return await conversation_service.list_conversations(db,user_id,space_id)

@router.post("/{space_id}/conversations",response_model=ConversationOut,status_code=201)
async def create_conversation(space_id:int,payload:ConversationCreate,db:AsyncSession=Depends(get_db),user_id:int=Depends(get_current_user_id)):
    return await conversation_service.create_conversation(db, user_id, space_id, payload.title)



