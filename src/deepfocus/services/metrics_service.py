"""运维指标：把 df_trace 的原始日志聚合成可读的统计。

三条设计原则：
1. **只读** —— 不写库、不调模型，可以随时跑，零成本。
2. **比率在服务层算好** —— 调用方（脚本 / API）不做算术，避免各自算错。
3. **N/A ≠ 0** —— 没有数据时返回 None，不是 0。
   "这个窗口没有请求" 和 "平均耗时 0ms" 是两件完全不同的事。

⚠️ 为什么不抛异常：
   这里判断的全是"数据说明了问题"（慢、失败率高、召回差），不是"程序出错了"。
   抛异常会让调用方连指标都看不到。异常只留给真正的程序故障（连不上库）。
"""

from deepfocus.repositories import trace_repo


def _r(v, ndigits: int = 1):
    """None 原样返回 None —— 不要用 `or 0` 把"没数据"变成"零"。"""
    return round(float(v), ndigits) if v is not None else None


async def rag_metrics(db, user_id: int, hours: int = 24) -> dict:
    """检索层的运维指标快照。"""
    raw = await trace_repo.aggregate_rag_metrics(db, user_id, hours)
    total = raw.get("total") or 0

    def rate(n) -> float:
        # 除零保护：没有请求时返回 0.0，不返回 nan（JSON / 前端都会炸）
        return round((n or 0) / total, 4) if total else 0.0

    metrics = {
        "window_hours": hours,
        "total_requests": total,
        "latency_ms": {
            "p50": _r(raw.get("p50")),
            "p95": _r(raw.get("p95")),
            "p99": _r(raw.get("p99")),
            "max": raw.get("max_latency"),
        },
        "status": {
            "ok": raw.get("ok_count") or 0,
            "empty": raw.get("empty_count") or 0,
            "degraded": raw.get("degraded_count") or 0,
        },
        "rates": {
            "degraded": rate(raw.get("degraded_count")),     # 真故障
            "zero_recall": rate(raw.get("empty_count")),     # 不是故障：知识库缺内容
        },
        "context": {
            "avg_chunks": _r(raw.get("avg_context_chunks"), 2),
            "avg_backfilled": _r(raw.get("avg_backfilled"), 2),
            "backfill_rate": rate(raw.get("backfilled_count")),
        },
    }
    metrics["health"] = _judge(metrics)
    return metrics


async def tool_metrics(db, user_id: int, hours: int = 24) -> dict:
    """Agent 工具调用的运维指标（2026-11-30）。

    和检索指标分开一个接口：工具是"模型决定调几次"的随机维度，
    和检索的"每轮固定一次"不可混在一起算比率。
    """
    raw = await trace_repo.aggregate_tool_metrics(db, user_id, hours)
    total = raw.get("total") or 0

    def rate(n) -> float:
        return round((n or 0) / total, 4) if total else 0.0

    by_tool = []
    for row in await trace_repo.aggregate_tool_by_name(db, user_id, hours):
        by_tool.append({
            "tool": row.get("tool") or "unknown",
            "total": row.get("total") or 0,
            "ok": row.get("ok_count") or 0,
            "empty": row.get("empty_count") or 0,
            "degraded": row.get("degraded_count") or 0,
            "denied": row.get("denied_count") or 0,
            "p50": _r(row.get("p50")),
            "p95": _r(row.get("p95")),
            "avg_result_chars": _r(row.get("avg_result_chars"), 0),
        })

    metrics = {
        "window_hours": hours,
        "total_calls": total,
        "latency_ms": {
            "p50": _r(raw.get("p50")),
            "p95": _r(raw.get("p95")),
            "p99": _r(raw.get("p99")),
            "max": raw.get("max_latency"),
        },
        "status": {
            "ok": raw.get("ok_count") or 0,
            "empty": raw.get("empty_count") or 0,
            "degraded": raw.get("degraded_count") or 0,
            "denied": raw.get("denied_count") or 0,
        },
        "rates": {
            "degraded": rate(raw.get("degraded_count")),
            # denied = 用户在确认卡上点了"不要这版"或取消删除，是正常交互，不是故障
            "denied": rate(raw.get("denied_count")),
        },
        "result_chars": {
            "avg": _r(raw.get("avg_result_chars"), 0),
            "max": raw.get("max_result_chars"),
        },
        "by_tool": by_tool,
    }
    metrics["health"] = _judge_tools(metrics)
    return metrics


def _judge_tools(m: dict) -> list[str]:
    """工具调用的"人话结论"。空列表 = 正常。

    和检索判词分开：denied 是用户取消，绝不能写成"失败"。
    """
    notes: list[str] = []
    total = m["total_calls"]

    if total == 0:
        return [f"最近 {m['window_hours']} 小时内没有工具调用"]

    p95 = m["latency_ms"]["p95"]
    if p95 is not None and p95 > 3000:
        notes.append(f"工具 P95 = {p95:.0f}ms 超过 3s，检查检索 / 数据库连接")

    degraded = m["rates"]["degraded"]
    if degraded > 0.05:
        n = m["status"]["degraded"]
        notes.append(f"工具失败率 {degraded:.1%}（{n}/{total}）超过 5%，检查工具异常")

    avg_chars = m["result_chars"]["avg"]
    if avg_chars is not None and avg_chars > 5000:
        notes.append(f"工具平均返回 {avg_chars:.0f} 字，接近上下文预算，考虑瘦身工具结果")

    mx = m["latency_ms"]["max"]
    # p95 很小时（测试数据/极快工具）不算长尾：否则会得到"39077 倍"这种荒谬判词
    if p95 and p95 >= 50 and mx and mx > p95 * 5 and mx - p95 >= 500:
        notes.append(f"工具最大耗时 {mx}ms 是 P95 的 {mx / p95:.1f} 倍，存在长尾")

    return notes


def _judge(m: dict) -> list[str]:
    """把指标翻译成人能看懂的结论。空列表 = 一切正常。

    每条都要带具体数字 —— "失败率偏高" 没用，"失败率 7.3%" 才知道多严重。
    """
    notes: list[str] = []
    total = m["total_requests"]

    if total == 0:
        return [f"最近 {m['window_hours']} 小时内没有检索请求"]

    p95 = m["latency_ms"]["p95"]
    if p95 is not None and p95 > 800:
        notes.append(f"检索 P95 = {p95:.0f}ms 超过 800ms，看 embedding 服务是否变慢")

    degraded = m["rates"]["degraded"]
    if degraded > 0.05:
        notes.append(f"检索失败率 {degraded:.1%} 超过 5%，检查 LLM / 数据库连接")

    zero_recall = m["rates"]["zero_recall"]
    if zero_recall > 0.3:
        notes.append(
            f"零召回率 {zero_recall:.1%} 超过 30% —— 这是「知识库缺内容」，不是故障"
        )

    backfill_rate = m["context"]["backfill_rate"]
    avg_chunks = m["context"]["avg_chunks"]
    if backfill_rate > 0 and avg_chunks is not None and avg_chunks > 12:
        notes.append(f"平均上下文 {avg_chunks:.1f} 条偏多，检查 RAG_SECTION_EXPAND_WINDOW")

    mx = m["latency_ms"]["max"]
    if p95 and mx and mx > p95 * 3:
        notes.append(f"最大耗时 {mx}ms 是 P95 的 {mx / p95:.1f} 倍，存在长尾")

    return notes
