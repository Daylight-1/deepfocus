import secrets

from deepfocus.core.exceptions import InvalidCredentials, UsernameExists
from deepfocus.core.security import hash_password, verify_password
from deepfocus.models import User
from deepfocus.repositories import user_repo

# 三个失败分支共用同一句，写成常量防止手写漂移
_AUTH_FAILED = "用户名或密码错误"

# 用户不存在时也要烧掉同样的时间，防用户名枚举（ARCH §12.3）。
# 必须模块级算一次 —— 放进函数里每次登录会多花 137ms。
_DUMMY_HASH = hash_password(secrets.token_hex(16))


async def user_login(db, username: str, password: str) -> User:
    """登录：查人 → 验密 → 查启用。三个失败分支对外不可区分。"""
    user = await user_repo.get_by_username(db, username)
    if user is None:
        verify_password(password, _DUMMY_HASH)  # 把 137ms 花掉
        raise InvalidCredentials(_AUTH_FAILED)

    if not verify_password(password, user.password_hash):
        raise InvalidCredentials(_AUTH_FAILED)

    if not user.is_active:  # ← 必须在验密之后
        raise InvalidCredentials(_AUTH_FAILED)

    return user


async def register_user(db, username: str, password: str) -> User:
    """注册：查重 → 哈希 → 落库。

    密码强度由 schema（RegisterIn）保证，这里不再重复判断。

    ⚠️ 并发下两个同名请求可能**双双通过查重**，后到的撞 df_user.username
       唯一约束 → IntegrityError 处理器变成 409 CONFLICT。两种 409 来源不同
       （业务主动判断 vs 数据库兜底），对前端是同一件事，都是对的。
    """
    if await user_repo.get_by_username(db, username) is not None:
        raise UsernameExists("用户名已存在")

    user = await user_repo.create(db, username, hash_password(password))
    await db.commit()
    return user
