"""Agent 层中间件（2026-12-01）。

目前只有一样：**评测用工具故障注入**。

为什么单独一个模块、不塞在 `graph.py`：
`graph.py` 只负责“把节点和边装起来”，中间件是横切逻辑（日志、注入、限流、
审计等以后都往这里放）。放在图装配文件里会把“图长什么样”和“评测怎么作弊”
混在一起，读图的人还得跳过一段测试代码。

⚠️ 生产默认不注入：`EVAL_FAULT_TOOLS` 不设 / `env=prod` 时 `make_fault_wrapper()`
返回 `None`，`ToolNode` 行为完全不变。
"""

from __future__ import annotations

import json
import os
from typing import Any

from langchain_core.messages import ToolMessage

from deepfocus.core.config import get_settings


def eval_fault_tools() -> set[str]:
    """评测注入的工具名集合；生产环境返回空集。"""
    if get_settings().env == "prod":
        return set()
    raw = os.getenv("EVAL_FAULT_TOOLS", "")
    return {name.strip() for name in raw.split(",") if name.strip()}


def make_fault_wrapper():
    """给 `ToolNode(awrap_tool_call=...)` 用的中间件；没配置故障时返回 None。

    命中故障的工具**不会真的执行**，直接返回一个 `degraded` 的 `ToolMessage`，
    让模型走“工具暂时不可用”的降级话术；用来验证“查不了时会不会硬编”。
    """
    names = eval_fault_tools()
    if not names:
        return None

    async def wrap(request: Any, execute: Any):
        tool_call = getattr(request, "tool_call", None) or {}
        name = tool_call.get("name")
        if name in names:
            return ToolMessage(
                content=json.dumps(
                    {
                        "status": "degraded",
                        "error": {
                            "code": "DB_UNAVAILABLE",
                            "message": "评测注入：该工具暂时不可用",
                        },
                        "hint": "告诉用户资料检索暂时不可用，不要编造笔记内容。",
                    },
                    ensure_ascii=False,
                ),
                tool_call_id=tool_call.get("id"),
                name=name,
            )
        return await execute(request)

    return wrap


__all__ = ["eval_fault_tools", "make_fault_wrapper"]