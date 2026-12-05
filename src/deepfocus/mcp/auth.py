"""MCP 只读服务的身份上下文。

MCP tool 参数由模型控制，**绝不能**把 user_id / space_id 放进参数。
身份只从短期 JWT 里取；server 侧用 ContextVar 传给 tool。
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from deepfocus.core.security import decode_mcp_token


@dataclass(frozen=True)
class MCPContext:
    user_id: int
    space_id: int | None
    scopes: tuple[str, ...]


_current: ContextVar[MCPContext | None] = ContextVar("deepfocus_mcp_context", default=None)


def current_context() -> MCPContext | None:
    return _current.get()


def require_context() -> MCPContext:
    ctx = current_context()
    if ctx is None:
        raise RuntimeError("MCP context 未注入：请求缺少有效 Authorization")
    return ctx


def require_scope(scope: str) -> MCPContext:
    ctx = require_context()
    if scope not in ctx.scopes:
        raise PermissionError(f"MCP token 缺少 scope: {scope}")
    return ctx


class MCPAuthMiddleware:
    """校验 `Authorization: Bearer <mcp context jwt>`，并注入 ContextVar。"""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        raw = headers.get(b"authorization", b"").decode("latin-1")
        token = raw[7:].strip() if raw.lower().startswith("bearer ") else ""
        payload = decode_mcp_token(token) if token else None
        if not payload:
            await self._unauthorized(send)
            return

        try:
            ctx = MCPContext(
                user_id=int(payload["sub"]),
                space_id=payload.get("space_id"),
                scopes=tuple(payload.get("scope") or ()),
            )
        except (KeyError, TypeError, ValueError):
            await self._unauthorized(send)
            return

        reset = _current.set(ctx)
        try:
            await self.app(scope, receive, send)
        finally:
            _current.reset(reset)

    @staticmethod
    async def _unauthorized(send: Any) -> None:
        body = b'{"error":"unauthorized"}'
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


__all__ = [
    "MCPAuthMiddleware",
    "MCPContext",
    "current_context",
    "require_context",
    "require_scope",
]