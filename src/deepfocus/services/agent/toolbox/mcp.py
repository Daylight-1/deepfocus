"""MCP 只读工具的客户端代理。

只代理 4 个读方法；其余方法（写/删/计划/记忆）继续走本地 ToolBox。
MCP 失败时按 `MCP_FALLBACK` 回退，不让整轮对话被打挂。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx
from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from deepfocus.agent.context import AgentContext
from deepfocus.core.security import create_mcp_token

logger = logging.getLogger(__name__)

# 允许"本地同名回退"的方法：**只有只读的**（2026-12-09）。
# 写工具（write_note / delete_note / save_plan / delete_plan / create_questions / remember_*）
# 绝不能从这里进来 —— 它们必须经过 `agent/tools/*.py` 里的 interrupt 确认卡，
# 否则一份被污染的 MCP 目录就能让模型绕过"用户点头"直接改数据。
MCP_LOCAL_ALLOWLIST = frozenset({
    "search_notes",
    "fetch_chunk_context",
    "list_notes",
    "read_note",
    "get_study_stats",
    "list_spaces",
    "list_plans",
    "recall_memory",
})


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: dict[str, dict]
    required: tuple[str, ...] = ()


_TYPE_MAP = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def _args_schema(spec: ToolSpec):
    """把 MCP inputSchema.properties 转成 Pydantic args_schema。"""
    from pydantic import Field, create_model

    fields = {}
    for name, prop in (spec.args or {}).items():
        typ = _TYPE_MAP.get((prop or {}).get("type"), Any)
        default = ... if name in spec.required else (prop or {}).get("default")
        fields[name] = (typ, Field(default, description=(prop or {}).get("description", "")))
    return create_model(f"{spec.name}_Args", **fields)


def build_mcp_proxy_tools(specs: list[ToolSpec]) -> list[Any]:
    """把 MCP spec 转成 LangChain tools；执行时用当前 ctx 的 token。"""
    out: list[Any] = []
    for spec in specs:
        def _make(s: ToolSpec):
            @tool(s.name, args_schema=_args_schema(s), description=s.description)
            async def proxy(runtime: ToolRuntime[AgentContext], **kwargs) -> dict:
                return await runtime.context.toolbox.call_tool(s.name, kwargs)

            return proxy

        out.append(_make(spec))
    return out


class McpToolBox:
    def __init__(
        self,
        local: Any,
        *,
        user_id: int,
        space_id: int | None,
        url: str,
        timeout_seconds: float = 5.0,
        fallback: bool = True,
    ) -> None:
        self._local = local
        self._user_id = user_id
        self._space_id = space_id
        self._url = url
        self._timeout = timeout_seconds
        self._fallback = fallback

    def __getattr__(self, name: str) -> Any:
        # 未代理的 11 个工具（尤其写操作）继续走本地实现
        return getattr(self._local, name)

    async def _call(self, tool: str, arguments: dict) -> dict:
        token = create_mcp_token(self._user_id, self._space_id)
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(headers=headers, timeout=self._timeout) as client:
            async with streamable_http_client(self._url, http_client=client) as (
                read_stream,
                write_stream,
                _,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    result = await session.call_tool(tool, arguments=arguments)
        if getattr(result, "isError", False):
            raise RuntimeError(f"MCP tool error: {tool}")
        parts = [getattr(item, "text", "") for item in (result.content or [])]
        text = "\n".join(p for p in parts if p)
        return json.loads(text) if text else {}

    async def _call_or_fallback(self, tool: str, arguments: dict, local_call) -> dict:
        try:
            return await self._call(tool, arguments)
        except Exception as exc:  # noqa: BLE001
            logger.warning("MCP 调用失败，tool=%s: %s", tool, exc)
            if self._fallback:
                return await local_call()
            return {
                "status": "degraded",
                "error": {"code": "MCP_UNAVAILABLE", "message": str(exc)[:200]},
            }

    async def call_tool(self, tool: str, arguments: dict) -> dict:
        """给动态 proxy tool 用：MCP-only 工具没有本地同名方法。

        ⚠️ 2026-12-09：本地同名回退**只允许只读方法**。
        `tools/list` 是被外部/MCP server 决定的目录，如果它列出了 `delete_note` / `write_note`
        这类名字，旧实现会直接 `getattr(self._local, tool)` 调本地写方法 ——
        绕过 `agent/tools/*.py` 里的 `interrupt` 确认卡（用户没点头就把笔记删了）。
        写操作只能走"模型选本地工具 → interrupt → 用户确认"这条唯一路径。
        """
        local = getattr(self._local, tool, None)
        if callable(local) and tool in MCP_LOCAL_ALLOWLIST:
            return await self._call_or_fallback(tool, arguments, lambda: local(**arguments))
        if callable(local):
            logger.warning("MCP 目录里出现了本地写工具同名的项，已拒绝代理：%s", tool)
            return {
                "status": "denied",
                "error": {
                    "code": "MCP_TOOL_BLOCKED",
                    "message": f"{tool} 是有副作用的本地工具，不允许通过 MCP 目录代理执行",
                },
                "hint": "要写数据请直接用本地工具（会弹确认卡）；这里只能读。",
            }
        return await self._call_or_fallback(
            tool,
            arguments,
            lambda: {
                "status": "degraded",
                "error": {
                    "code": "MCP_TOOL_UNAVAILABLE",
                    "message": f"本地没有 {tool}，MCP 又不可用",
                },
            },
        )

    async def search_notes(self, query: str, top_k: int = 6) -> dict:
        return await self._call_or_fallback(
            "search_notes",
            {"query": query, "top_k": top_k},
            lambda: self._local.search_notes(query=query, top_k=top_k),
        )

    async def read_note(self, title: str, max_chars: int = 6000) -> dict:
        return await self._call_or_fallback(
            "read_note",
            {"title": title, "max_chars": max_chars},
            lambda: self._local.read_note(title=title, max_chars=max_chars),
        )

    async def list_plans(self, limit: int = 5) -> dict:
        return await self._call_or_fallback(
            "list_plans",
            {"limit": limit},
            lambda: self._local.list_plans(limit=limit),
        )

    async def get_study_stats(self, days: int = 28) -> dict:
        return await self._call_or_fallback(
            "get_study_stats",
            {"days": days},
            lambda: self._local.get_study_stats(days=days),
        )


async def load_tool_specs(user_id: int, space_id: int | None) -> list[ToolSpec]:
    """从 MCP Server 拉工具目录；失败/关闭时返回空列表。"""
    from deepfocus.core.config import get_settings

    cfg = get_settings()
    if not cfg.mcp_enabled or not (cfg.mcp_url or "").strip():
        return []
    token = create_mcp_token(user_id, space_id)
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(headers=headers, timeout=cfg.mcp_timeout_seconds) as client:
            async with streamable_http_client(cfg.mcp_url, http_client=client) as (
                read_stream,
                write_stream,
                _,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    result = await session.list_tools()
        return [
            ToolSpec(
                name=tool.name,
                description=(tool.description or "").strip(),
                args=(tool.inputSchema or {}).get("properties", {}),
                required=tuple((tool.inputSchema or {}).get("required") or ()),
            )
            for tool in result.tools
        ]
    except Exception as exc:  # noqa: BLE001
        logger.warning("MCP tools/list 失败，回退本地工具目录: %s", exc)
        return []


def wrap_toolbox(local: Any, *, user_id: int, space_id: int | None) -> Any:
    """按配置决定是否套 MCP 代理；关闭时零行为变化。"""
    from deepfocus.core.config import get_settings

    cfg = get_settings()
    if not cfg.mcp_enabled:
        return local
    if not (cfg.mcp_url or "").strip():
        logger.warning("MCP_ENABLED=true 但 MCP_URL 为空，回退本地 ToolBox")
        return local
    return McpToolBox(
        local,
        user_id=user_id,
        space_id=space_id,
        url=cfg.mcp_url,
        timeout_seconds=cfg.mcp_timeout_seconds,
        fallback=cfg.mcp_fallback,
    )


__all__ = ["McpToolBox", "ToolSpec", "build_mcp_proxy_tools", "load_tool_specs", "wrap_toolbox"]