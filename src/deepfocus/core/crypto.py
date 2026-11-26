"""密钥加解密（2026-11-26）：用应用 JWT 密钥派生 Fernet key。

为什么不直接存明文：用户把自己的模型 Key 交给产品，是信任；一旦数据库泄露，
明文 Key 等于把用户的钱包交出去。这里用对称加密，密钥只存在于进程环境（jwt_secret）。

⚠️ 轮换 jwt_secret 会让已存的 Key 解不开 —— 那时应当让用户重新填一次，
   而不是静默失败（service 层会捕获并返回"请重新填写"）。
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from deepfocus.core.config import get_settings


def _fernet() -> Fernet:
    raw = get_settings().jwt_secret
    secret = raw.get_secret_value() if hasattr(raw, "get_secret_value") else str(raw)
    digest = hashlib.sha256(f"{secret}::deepfocus-llm-key".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str | None:
    """解不开（换了密钥/密文损坏）返回 None，由调用方决定怎么提示。"""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def mask(value: str | None) -> str | None:
    """只露头尾：`sk-ab…wxyz`。用于接口回显。"""
    if not value:
        return None
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}…{value[-4:]}"