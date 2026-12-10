"""给指定账号重设密码（scrypt 哈希后写回 df_user）。

用法：
    .\\.venv\\Scripts\\python.exe scripts\\set_password.py demo_user
    # 交互式输入两遍，不回显、不进 shell 历史

    # 自动化场景（例如初始化环境）：
    $env:DF_PASSWORD="..."; .\\.venv\\Scripts\\python.exe scripts\\set_password.py demo_user

为什么用脚本而不是接口：
    本版本不提供改密码接口（docs/API.md §7.5）。账号是运维动作，
    开一个"旧密码 + 新密码"的接口等于多一个暴露面，脚本足够。

⚠️ 改完密码后，已签发的 JWT 仍然有效到过期（最长 120 分钟）。
   因为鉴权是无状态的，服务端不存 token，没有任何办法单独作废一张。
   要立刻让所有旧 token 失效，只能轮换 JWT_SECRET（代价：所有人一起下线）。
   这是"方案 A：纯 JWT"的已知缺陷，见 docs/ARCH.md §12.4。
"""

import argparse
import asyncio
import getpass
import os
import sys

from deepfocus.core.db import SessionLocal
from deepfocus.core.security import hash_password
from deepfocus.repositories import user_repo

MIN_LEN = 8
MAX_LEN = 128


def _validate(password: str) -> str | None:
    """返回错误信息；通过则返回 None。"""
    if len(password) < MIN_LEN:
        return f"太短：至少 {MIN_LEN} 个字符"
    if len(password) > MAX_LEN:
        return f"太长：最多 {MAX_LEN} 个字符"
    return None


def _read_password() -> str:
    """交互式读两遍；getpass 不回显，也不进 shell 历史。"""
    while True:
        first = getpass.getpass("新密码（输入不回显）: ")
        err = _validate(first)
        if err:
            print(f"  {err}")
            continue
        second = getpass.getpass("再输一次: ")
        if first != second:
            print("  两次输入不一致，重来")
            continue
        return first


async def _run(username: str, password: str) -> int:
    async with SessionLocal() as db:
        user = await user_repo.get_by_username(db, username)
        if user is None:
            print(f"没有这个账号: {username}")
            return 1

        user.password_hash = hash_password(password)
        await db.commit()
        print(f"已更新账号 {username}（id={user.id}）的密码")
        print("注意：旧 JWT 仍有效到过期（最长 120 分钟）—— 无状态鉴权的已知缺陷")
        return 0


def main() -> int:
    # Windows 控制台默认 GBK：遇到 GBK 表示不了的字符（如 ⚠）会抛
    # UnicodeEncodeError，而且是在"已经改完库"之后崩 —— 状态与输出不一致。
    # 这里把编码错误降级成替换符，宁可少显示一个符号，也不让脚本半路死掉。
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="给指定账号重设密码")
    ap.add_argument("username", help="登录名，例如 demo_user")
    ap.add_argument(
        "--password-stdin-from-env",
        action="store_true",
        help="从环境变量 DF_PASSWORD 读取密码（自动化用；注意它会留在进程环境里）",
    )
    args = ap.parse_args()

    env_password = os.getenv("DF_PASSWORD") if args.password_stdin_from_env else None
    if args.password_stdin_from_env and not env_password:
        print("传了 --password-stdin-from-env 但 DF_PASSWORD 是空的")
        return 1

    if env_password:
        err = _validate(env_password)
        if err:
            print(f"DF_PASSWORD 不合格：{err}")
            return 1
        password = env_password
    else:
        password = _read_password()

    return asyncio.run(_run(args.username, password))


if __name__ == "__main__":
    sys.exit(main())
