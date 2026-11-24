"""检索层运维指标快照：读 df_trace，算分位数和比率，打一张表。

用法：
    .\\.venv\\Scripts\\python.exe scripts\\metrics.py                 # 最近 24 小时
    .\\.venv\\Scripts\\python.exe scripts\\metrics.py --hours 1        # 最近 1 小时
    .\\.venv\\Scripts\\python.exe scripts\\metrics.py --json           # 输出 JSON

为什么要有这个脚本：
    改代码之前，先知道"现在多快、多稳"。没有这个，所有优化都是凭感觉。
    企业里这一步是监控看板（Prometheus + Grafana），这里是它的最小版本。
"""

import argparse
import asyncio
import json

from deepfocus.core.db import SessionLocal
from deepfocus.services import metrics_service


def _fmt_ms(v) -> str:
    """None 显示成 N/A —— 不要显示 0ms，那会让人以为快到不花时间。"""
    return "N/A" if v is None else f"{v:.0f}ms"


def _print_table(m: dict) -> None:
    total = m["total_requests"]
    print(f"\n=== 检索指标 · 最近 {m['window_hours']} 小时 · {total} 次请求 ===\n")

    if total == 0:
        print("  （窗口内没有检索请求，换个 --hours 试试）")
        print("  提示：先起服务问几次，或在评测里跑一轮 audit")
        return

    lat = m["latency_ms"]
    print(f"  延迟      P50 {_fmt_ms(lat['p50'])} | P95 {_fmt_ms(lat['p95'])} | "
          f"P99 {_fmt_ms(lat['p99'])} | 最大 {_fmt_ms(lat['max'])}")

    st = m["status"]
    print(f"  状态      ok {st['ok']} | empty {st['empty']} | degraded {st['degraded']}")

    rt = m["rates"]
    print(f"  比率      失败 {rt['degraded']:.1%} | 零召回 {rt['zero_recall']:.1%}")

    ctx = m["context"]
    if ctx["avg_chunks"] is not None:
        print(f"  上下文    平均 {ctx['avg_chunks']:.2f} 条 | "
              f"回填 {ctx['avg_backfilled']:.2f} 条 | 回填率 {ctx['backfill_rate']:.1%}")

    notes = m["health"]
    if notes:
        print("\n  ⚠️ 提示")
        for n in notes:
            print(f"    · {n}")
    else:
        print("\n  ✅ 一切正常")


async def main() -> None:
    ap = argparse.ArgumentParser(description="检索层运维指标快照")
    ap.add_argument("--hours", type=int, default=24, help="统计时间窗口（小时），默认 24")
    ap.add_argument("--user", type=int, default=1, help="用户 ID，默认 1")
    ap.add_argument("--json", action="store_true", help="输出 JSON（方便接监控/脚本调用）")
    args = ap.parse_args()

    async with SessionLocal() as db:
        m = await metrics_service.rag_metrics(db, args.user, args.hours)

    if args.json:
        print(json.dumps(m, ensure_ascii=False, indent=2))
    else:
        _print_table(m)


if __name__ == "__main__":
    asyncio.run(main())