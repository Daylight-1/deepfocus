"""离线灌库：把语料目录整批读入向量库。

用法：
    cd /e/DeepFocus && .venv/Scripts/python.exe scripts/ingest/ingest_notes.py
    ... scripts/ingest/ingest_notes.py --corpus /path/to/notes --user-id 1

幂等：同一 source_name 会先删后插，重复跑不会产生两份。
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _common import resolve_corpus

from deepfocus.core.db import SessionLocal
from deepfocus.services.space_service import ensure_default_space
from deepfocus.services.rag import NotesIngestor


async def main() -> None:
    parser = argparse.ArgumentParser(description="离线灌库")
    parser.add_argument("--corpus", type=Path, default=None, help="语料根目录（默认 .env 的 RAG_CORPUS_DIR）")
    parser.add_argument("--user-id", type=int, default=1, help="资料归属用户")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(message)s",
        datefmt="%H:%M:%S",
    )

    corpus = resolve_corpus(args.corpus)
    # 空间维度：脚本没有"选空间"这一步，先落到默认空间（未分类）
    async with SessionLocal() as db:
        space_id = (await ensure_default_space(db, args.user_id)).id
        await db.commit()
    stats = await NotesIngestor(corpus, args.user_id, space_id).run()
    print("\n完成：", stats)


if __name__ == "__main__":
    asyncio.run(main())
