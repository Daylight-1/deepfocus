"""工具调用留痕的落库适配器。

这是 `services/agent/` 里**唯一**一处开数据库连接的地方，而且只做三件事：
开 session → 调 repo（SQL 在 repo 里）→ commit。

为什么不复用请求的 session（ADR-007）：
    业务事务回滚时，这次工具调用**仍然真实发生过**，痕迹必须留下。
    共用 session 会被一起回滚，第 4 步的「工具选择准确率」就会缺数据。

为什么单独一个文件、而不是塞进 `toolbox.py`：
    方案 C 的约定是「ToolBox 只管整理 payload、不管连接」。
    把连接放这里，`toolbox.py` 里就没有一行开连接的代码，单测传假回调即可。

⚠️ 这里不写任何 SQL：INSERT 在 `trace_repo.create` 里。
"""

from __future__ import annotations

from typing import Any

from deepfocus.core.db import SessionLocal
from deepfocus.repositories import trace_repo
from deepfocus.services.agent.toolbox import TelemetryWriter


async def write_tool_trace(
    user_id: int, payload: dict[str, Any], conversation_id: int | None = None
) -> None:
    """把一条工具调用记录写进 `df_trace(kind='tool')`。

    `conversation_id` 用于把“第 N 题的这次工具调用”串回会话（Agent 评测/排障）；
    旧调用方不传也没关系，列为空。

    ⚠️ 失败会原样抛出：要不要吞由调用方决定（`ToolBox._trace` 会吞掉并留日志，
    因为"记账失败"不该把"工具结果"一起弄丢）。
    """
    data = dict(payload)                      # 复制一份，不改调用方的 dict
    latency_ms = data.pop("latency_ms", None)  # 列上已经有一份，payload 里不重复存
    query = (data.get("args") or {}).get("query")

    async with SessionLocal() as db:
        await trace_repo.create(
            db,
            user_id=user_id,
            kind="tool",
            query=query,
            payload=data,
            latency_ms=latency_ms,
            conversation_id=conversation_id,
        )
        await db.commit()


def make_tool_trace_writer(
    user_id: int, conversation_id: int | None = None
) -> TelemetryWriter:
    """造一个绑定好 `user_id`（和可选会话）的回调，签名与 `TelemetryWriter` 对齐。

    入口装配时用：
        toolbox = ToolBox(SessionLocal, user_id, telemetry=make_tool_trace_writer(user_id, conv_id))
    （工具箱持 session 工厂，每次工具调用自己开 session —— 见 docs/AGENT.md §4.2）
    """

    async def write(payload: dict[str, Any]) -> None:
        await write_tool_trace(user_id, payload, conversation_id=conversation_id)

    return write