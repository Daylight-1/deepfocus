from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models import Trace


async def create(
    db: AsyncSession, *, user_id: int, kind: str,
    query: str | None, payload: dict, latency_ms: int | None = None,
    conversation_id: int | None = None,
) -> None:
    db.add(
        Trace(
            user_id=user_id,
            kind=kind,
            query=query,
            payload=payload,
            latency_ms=latency_ms,
            conversation_id=conversation_id,
        )
    )
    await db.flush()


async def aggregate_rag_metrics(db: AsyncSession, user_id: int, hours: int = 24) -> dict:
    """把 df_trace 里 kind='rag' 的原始日志聚合成运维指标。

    设计要点（踩过才写下来的）：
    1. **分位数在库里算**（percentile_cont），不拉回 Python ——
       数据量大时拉回来排序会爆内存，而且库函数更快更准。
    2. **payload->>'x' 是 text**，做算术必须显式 `::int`，
       否则 PostgreSQL 直接报 `function sum(text) does not exist`。
    3. **用 filter (where ...) 分类计数**，比 sum(case when ...) 干净。
    4. `empty` 和 `degraded` 必须分开数：
       empty = 检索正常但没达到阈值（知识库缺内容），degraded = 检索报错（真故障）。
       混在一起会把"缺内容"误判成"系统坏了"。
    """
    row = (
        await db.execute(
            text(
                """
                select
                  count(*)                                                    as total,
                  percentile_cont(0.50) within group (order by latency_ms)     as p50,
                  percentile_cont(0.95) within group (order by latency_ms)     as p95,
                  percentile_cont(0.99) within group (order by latency_ms)     as p99,
                  max(latency_ms)                                             as max_latency,
                  count(*) filter (where payload->>'status' = 'ok')            as ok_count,
                  count(*) filter (where payload->>'status' = 'empty')         as empty_count,
                  count(*) filter (where payload->>'status' = 'degraded')      as degraded_count,
                  avg((payload->>'context_chunks')::int)                       as avg_context_chunks,
                  avg((payload->>'backfilled')::int)                           as avg_backfilled,
                  count(*) filter (where (payload->>'backfilled')::int > 0)    as backfilled_count
                from df_trace
                where kind = 'rag'
                  and user_id = :u
                  and created_at > now() - make_interval(hours => :h)
                """
            ),
            {"u": user_id, "h": hours},
        )
    ).mappings().first()

    return dict(row) if row else {}


async def aggregate_tool_metrics(db: AsyncSession, user_id: int, hours: int = 24) -> dict:
    """把 df_trace 里 kind='tool' 的原始日志聚合成运维指标（2026-11-30）。

    工具留痕的 payload 形状见 `services/agent/toolbox/base.py::trace_tool_call`：
    `tool / args / status / result_chars / truncated / error`，`latency_ms` 落列上。
    `status` 有四种：ok / empty / degraded / denied（denied = 用户取消，不是故障）。
    """
    row = (
        await db.execute(
            text(
                """
                select
                  count(*)                                                    as total,
                  percentile_cont(0.50) within group (order by latency_ms)     as p50,
                  percentile_cont(0.95) within group (order by latency_ms)     as p95,
                  percentile_cont(0.99) within group (order by latency_ms)     as p99,
                  max(latency_ms)                                             as max_latency,
                  count(*) filter (where payload->>'status' = 'ok')            as ok_count,
                  count(*) filter (where payload->>'status' = 'empty')         as empty_count,
                  count(*) filter (where payload->>'status' = 'degraded')      as degraded_count,
                  count(*) filter (where payload->>'status' = 'denied')        as denied_count,
                  avg((payload->>'result_chars')::int)                         as avg_result_chars,
                  max((payload->>'result_chars')::int)                         as max_result_chars
                from df_trace
                where kind = 'tool'
                  and user_id = :u
                  and created_at > now() - make_interval(hours => :h)
                """
            ),
            {"u": user_id, "h": hours},
        )
    ).mappings().first()

    return dict(row) if row else {}


async def aggregate_tool_by_name(db: AsyncSession, user_id: int, hours: int = 24) -> list[dict]:
    """按工具名分组：每个工具调了多少次、成功/失败/取消各多少、P95 与平均返回字数。"""
    rows = (
        await db.execute(
            text(
                """
                select
                  coalesce(payload->>'tool', 'unknown')                        as tool,
                  count(*)                                                    as total,
                  percentile_cont(0.50) within group (order by latency_ms)     as p50,
                  percentile_cont(0.95) within group (order by latency_ms)     as p95,
                  count(*) filter (where payload->>'status' = 'ok')            as ok_count,
                  count(*) filter (where payload->>'status' = 'empty')         as empty_count,
                  count(*) filter (where payload->>'status' = 'degraded')      as degraded_count,
                  count(*) filter (where payload->>'status' = 'denied')        as denied_count,
                  avg((payload->>'result_chars')::int)                         as avg_result_chars
                from df_trace
                where kind = 'tool'
                  and user_id = :u
                  and created_at > now() - make_interval(hours => :h)
                group by 1
                order by total desc, tool
                limit 20
                """
            ),
            {"u": user_id, "h": hours},
        )
    ).mappings().all()

    return [dict(r) for r in rows]
