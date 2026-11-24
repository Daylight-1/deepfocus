from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.config import get_settings
from deepfocus.core.db import get_db
from deepfocus.core.exceptions import Forbidden
from deepfocus.core.security import create_access_token
from deepfocus.schemas.user import LoginIn, RegisterIn, TokenOut
from deepfocus.services import user_service

router = APIRouter()


def _token_response(user) -> TokenOut:
    """登录和注册共用：签 token + 拼响应体，保证两处形状完全一致。"""
    settings = get_settings()
    return TokenOut(
        access_token=create_access_token(user.id, user.username),
        token_type="bearer",
        expires_in=settings.jwt_expire_minutes * 60,     # 秒，不是分钟
        user={"id": user.id, "username": user.username},
    )


@router.post("/login", response_model=TokenOut)
async def login(payload: LoginIn, db: AsyncSession = Depends(get_db)):
    user = await user_service.user_login(db, payload.username, payload.password)
    return _token_response(user)


@router.post("/register", response_model=TokenOut, status_code=201)
async def register(payload: RegisterIn, db: AsyncSession = Depends(get_db)):
    """注册即登录：直接返回 token，省一次往返。

    默认关闭（ALLOW_SIGNUP=false）。403 而不是 404：
    路由确实存在，只是"这个操作现在被禁"，404 会让人以为接口写错了。
    """
    if not get_settings().allow_signup:
        raise Forbidden("注册已关闭")

    user = await user_service.register_user(db, payload.username, payload.password)
    return _token_response(user)
