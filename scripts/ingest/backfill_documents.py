"""回填 df_document：从已有分块聚合出文档行。

背景：df_document 是后加的表，库里已有的 1428 条分块没有对应的文档行，
列表页读 df_document 会是空的。这里按 source_name 聚合补出来。

可重复执行：ON CONFLICT DO UPDATE，跑几次结果一样。

用法：cd /e/DeepFocus && .venv/Scripts/python.exe scripts/ingest/backfill_documents.py
"""

import asyncio

from sqlalchemy import text

from deepfocus.core.db import SessionLocal

BACKFILL_SQL = text(
    """
    insert into df_document
        (user_id, source_name, origin_filename, status, chunk_count, token_count)
    select
        user_id,
        source_name,
        regexp_replace(source_name, '^.*/', ''),
        'done',
        count(*),
        coalesce(sum(token_count), 0)
    from df_document_chunk
    group by user_id, source_name
    on conflict (user_id, source_name) do update
    set origin_filename = excluded.origin_filename,
        chunk_count    = excluded.chunk_count,
        token_count    = excluded.token_count,
        status         = 'done',
        error_message  = null,
        updated_at     = now()
    """
)


async def main() -> None:
    async with SessionLocal() as db:
        result = await db.execute(BACKFILL_SQL)
        await db.commit()

        total = await db.scalar(text("select count(*) from df_document"))
        chunks = await db.scalar(text("select count(*) from df_document_chunk"))
        mismatched = await db.scalar(
            text(
                """
                select count(*) from df_document d
                where d.chunk_count <> (
                    select count(*) from df_document_chunk c
                    where c.user_id = d.user_id and c.source_name = d.source_name
                )
                """
            )
        )

    print(f"影响行数           : {result.rowcount}")
    print(f"df_document 行数   : {total}")
    print(f"df_document_chunk  : {chunks}")
    print(f"chunk_count 对不上 : {mismatched}  {'OK' if mismatched == 0 else 'CHECK'}")


if __name__ == "__main__":
    asyncio.run(main())
