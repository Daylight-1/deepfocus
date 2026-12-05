"""鉴权工具：密码哈希。

设计取舍（面试要能讲清）：
    - 密码用 scrypt（故意慢、吃内存），不用 md5/sha256（太快，暴力破解便宜）
    - 每个用户独立加盐，同一密码不同人算出来不同（防彩虹表）

JWT 签发/校验在第二步补进本文件。
"""
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone

import jwt
from jwt import InvalidTokenError

from deepfocus.core.config import get_settings

# scrypt 参数：n 越大越慢越安全。2**14 在普通机器上约 50~80ms，登录可接受。
# 别调太低（2**10 在 GPU 上秒破），也别太高（2**20 会让登录卡 1 秒以上）。
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


def hash_password(password: str) -> str:
    """返回「盐hex:哈希hex」。

    为什么要存盐：不存的话，验证时无法用同样的盐重算。
    为什么盐要随机：固定盐 = 所有人同密码同哈希，彩虹表一查就出来。
    """
    if not password:
        raise ValueError("密码不能为空")
    salt = os.urandom(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P
    )
    return f"{salt.hex()}:{dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """常量时间比较，防时序攻击（用 == 比较会因提前退出而泄露信息）。"""
    try:
        salt_hex, dk_hex = stored.split(":")
        salt = bytes.fromhex(salt_hex)
    except (ValueError, AttributeError):
        return False
    dk = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P
    )
    return hmac.compare_digest(dk.hex(), dk_hex)


ALGORITHM = "HS256"


def create_access_token(user_id: int, username: str) -> str:
    """签发 JWT。payload 只放三个字段。"""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),    # ← 用户 id（JWT 规范里 sub = subject，即"这 token 属于谁"）
        "name": username,   # ← 用户名，前端显示用，省一次查库
        "iat": now,    # ← 签发时间
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),    # ← 过期时间 = now + jwt_expire_minutes
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def decode_token(token: str) -> dict | None:
    """验签并解出 payload；任何异常都返回 None。"""
    settings = get_settings()
    try:
        return jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],      # ← 必须显式传，看下面第 3 条
            options={"require": ["exp", "sub"]},   # ← 缺字段直接拒
        )
    except InvalidTokenError:
        return None


MCP_AUDIENCE = "deepfocus-mcp"
MCP_SCOPES = ("notes:read", "plans:read", "stats:read")


def create_mcp_token(
    user_id: int,
    space_id: int | None,
    *,
    expires_seconds: int = 300,
    scopes: tuple[str, ...] = MCP_SCOPES,
) -> str:
    """给 MCP server 的短期上下文凭证；身份不能由模型参数传入。"""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "aud": MCP_AUDIENCE,
        "space_id": space_id,
        "scope": list(scopes),
        "iat": now,
        "exp": now + timedelta(seconds=expires_seconds),
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def decode_mcp_token(token: str) -> dict | None:
    """校验 MCP 上下文 token；任何异常都返回 None。"""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],
            audience=MCP_AUDIENCE,
            options={"require": ["exp", "sub", "aud"]},
        )
    except InvalidTokenError:
        return None
    if not set(payload.get("scope") or []).issubset(set(MCP_SCOPES)):
        return None
    return payload
