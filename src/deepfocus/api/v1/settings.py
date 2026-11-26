"""设置接口：账号、模型 Key（BYOK）、我的模型目录。

路由只做「解析 → 调 service → 返回」，Pydantic 模型都放在 schemas/setting.py。
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import get_db
from deepfocus.deps import get_current_user_id
from deepfocus.models.user import User
from deepfocus.schemas.setting import AccountOut, AvailableModelsOut, LlmSettingIn
from deepfocus.services import user_setting_service

router = APIRouter()


@router.get("/account", response_model=AccountOut)
async def get_account(
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """设置 / 个人主页头部：当前登录账号。"""
    user = await db.scalar(select(User).where(User.id == user_id))
    return AccountOut(
        user_id=user_id,
        username=user.username if user else "未知",
        created_at=user.created_at if user else None,
    )


@router.get("/llm")
async def get_llm_setting(
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """当前用的是自己的 Key 还是服务端默认；自己的只回掩码。"""
    return await user_setting_service.get_view(db, user_id)


@router.put("/llm")
async def save_llm_setting(
    payload: LlmSettingIn,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """保存自己的模型 Key / base_url / model / 推理等级。"""
    return await user_setting_service.save_llm(
        db,
        user_id,
        api_key=payload.api_key,
        base_url=payload.base_url,
        model=payload.model,
        thinking_level=payload.thinking_level,
        thinking_enabled=payload.thinking_enabled,
        enabled_models=payload.enabled_models,
        model_group=payload.model_group,
    )


@router.delete("/llm", status_code=200)
async def clear_llm_setting(
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """删除自己的 Key，回落到服务端默认。"""
    return await user_setting_service.clear_llm(db, user_id)


@router.get("/models/available", response_model=AvailableModelsOut)
async def available_models(
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """用当前 Key 探测供应商有哪些模型（GET {base_url}/models）。"""
    return await user_setting_service.detect_available(db, user_id)