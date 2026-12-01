r"""回收没有对话指向的 checkpoint 线程（孤儿 thread）。

什么时候用：
    删除对话时 checkpoint 清理失败（网络/DB 抖动），会留下一条没人引用的 thread。
    UUID 不会串会话，所以不紧急；但 checkpoint 里存着完整消息状态，一直堆着占库。

安全性：
    - 只删 checkpoint 三张表里、`thread_id` 不在 `df_conversation.thread_id` 里的线程；
    - **默认只打印不删**；确认列表没问题后加 `--yes` 才真删；
    - 在一个事务里删，任何一张表失败整体回滚。

用法：
    .\.venv\Scripts\python.exe scripts\gc_checkpoints.py            # 预览
    .\.venv\Scripts\python.exe scripts\gc_checkpoints.py --yes      # 真删
"""

import argparse
import asyncio
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from deepfocus.core.config import get_settings

# 子表先删、主表后删；反过来会撞外键（writes/blobs 引用 checkpoints 的 thread）
CHECKPOINT_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")


async def _orphan_threads(conn) -> list[str]:
    rows = await conn.execute(
        text(
            "SELECT DISTINCT thread_id FROM ("
            "  SELECT thread_id FROM checkpoints "
            "  UNION SELECT thread_id FROM checkpoint_blobs "
            "  UNION SELECT thread_id FROM checkpoint_writes"
            ") t"
        )
    )
    all_threads = {r[0] for r in rows if r[0]}
    live = {
        r[0]
        for r in await conn.execute(text("SELECT thread_id FROM df_conversation"))
        if r[0]
    }
    return sorted(all_threads - live)


async def main(dry_run: bool) -> int:
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.begin() as conn:
            orphans = await _orphan_threads(conn)
            if not orphans:
                print("没有孤儿 checkpoint thread，库是干净的。")
                return 0
            print(f"发现 {len(orphans)} 条孤儿 thread：")
            for tid in orphans[:20]:
                print(f"  - {tid}")
            if len(orphans) > 20:
                print(f"  ... 还有 {len(orphans) - 20} 条")
            if dry_run:
                print("\n这是预览（--dry-run）。确认无误后加 --yes 再跑一次。")
                return 0
            for table in CHECKPOINT_TABLES:
                await conn.execute(
                    text(f"DELETE FROM {table} WHERE thread_id = ANY(CAST(:ids AS text[]))"),
                    {"ids": orphans},
                )
            print(f"\n已删除 {len(orphans)} 条孤儿 thread（含 blobs/writes）。")
            return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="回收没有对话引用的 checkpoint thread")
    parser.add_argument(
        "--yes", action="store_true", help="真的删除；不加只预览（默认）"
    )
    args = parser.parse_args()
    sys.exit(asyncio.run(main(dry_run=not args.yes)))