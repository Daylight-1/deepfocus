from fastapi import Depends, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import get_db
from deepfocus.core.exceptions import Unauthorized
from deepfocus.core.security import decode_token
from deepfocus.models import Conversation
from deepfocus.schemas import conversation
from deepfocus.services import conversation_service

# auto_error=False：缺头时别让 FastAPI 自己抛 HTTPException(403)，
# 那个错误体是 {"detail": ...}，不是我们的 {"error": {...}}，前端解析会崩。
_bearer = HTTPBearer(auto_error=False)


async def get_current_user_id(
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> int:
    """从 Bearer token 解出 user_id，这是全站唯一的身份来源。

    ⚠️ 2026-11-24：`X-User-Id` 回退分支已删除。
    那个分支等于后门（任何人填 `X-User-Id: 1` 就是 1 号用户），
    留着就等于没有鉴权。现在只认 token。
    """
    if cred is None:
        raise Unauthorized("未登录")

    payload = decode_token(cred.credentials)
    if payload is None:
        # 过期 / 签名不符 / 格式错，对前端都是"这张票不能用了"
        raise Unauthorized("登录已过期，请重新登录")

    try:
        return int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        # sub 是字符串，理论上不会是别的；但签名合法、内容不是数字的情况
        # 一旦发生，应该是 401 而不是冒成 500
        raise Unauthorized("无效的登录凭证") from None


async def ensure_conversation_owner(
    conversation_id: int=Path(),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
) -> Conversation:
    conversation=await conversation_service.ensure_owner(db, user_id, conversation_id)
    return conversation

async def prepare_chat(
    conversation_id: int,
    payload: conversation.MessageCreate,                    # ← 依赖也能收请求体
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
) -> str|None:
    return await conversation_service.begin_chat_turn(
        db, user_id, conversation_id, payload.content, payload.skill
    )
