import logging
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import SessionLocal
from deepfocus.models.document import Document
from deepfocus.repositories import document_repo
from deepfocus.services.rag.embedding import embed_texts
from deepfocus.services.rag.loader import load_documents
from deepfocus.services.rag.splitter import split_document
from deepfocus.services.rag.store import ingest_document

logger = logging.getLogger(__name__)


async def ingest_text(
    db: AsyncSession,
    user_id: int,
    space_id: int,
    source_name: str,
    text: str,
    origin_filename: str | None = None,
    subject_id: int | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[Document, int]:
    """一篇文本 → 切分、向量化、入库。上传和离线灌库共用这一条链。

    事务由调用方管：这里只往 db 里写，不 begin、不 commit。

    `on_progress(done_batches, total_batches)`：向量化的批次进度回调（2026-12-08 加）。
    异步上传要让界面看到"卡在哪一步"，又不值得为它改表 —— 回调比轮询 DB 便宜。

    返回 (文档行, API 真实 token 数)。token 数给批量脚本统计成本用，
    它和 document.token_count 不是一个东西——后者是 cl100k 估算，比真实用量高约 9%。
    """
    chunks = split_document(text, source_name)
    vectors, tokens = await embed_texts(
        [c["content"] for c in chunks], on_progress=on_progress
    )
    await ingest_document(
        db,
        user_id,
        space_id,
        source_name,
        chunks,
        vectors,
        origin_filename=origin_filename,
        raw_text=text,
        subject_id=subject_id,
    )
    doc = await document_repo.get_by_source(db, user_id, space_id, source_name)
    if doc is None:
        # upsert 刚执行过，查不到说明事务里出了别的问题，别静默返回 None
        raise RuntimeError(f"入库后查不到文档：{source_name}")
    return doc, tokens


class NotesIngestor:
    """批量入库：遍历目录，逐篇调 ingest_text，累计统计。

    这里只剩"批量"这件事：遍历、开事务、记数。单篇怎么处理全在 ingest_text。
    """

    def __init__(self, root: Path, user_id: int, space_id: int) -> None:
        self.root = root
        self.user_id = user_id
        self.space_id = space_id
        self.document_count = 0
        self.chunk_count = 0
        self.embedding_tokens = 0

    async def run(self) -> dict[str, int]:
        """逐篇处理；失败时异常上抛，已完成文档保留，新失败文档回滚。

        skip_errors=True：解析不了的文件跳过，不影响其余篇目。
        """
        docs = load_documents(self.root, skip_errors=True)
        logger.info("待入库 %d 篇，用户 %d", len(docs), self.user_id)

        for index, doc in enumerate(docs, 1):
            # 每篇一个事务：一篇失败只回滚这一篇，已完成的保留。
            # 注意 db.begin() 只是标记事务开始，SQLAlchemy 延迟到第一次执行 SQL 才
            # 真正取连接——所以 ingest_text 里那几秒的 embedding 网络调用期间并没有
            # 占着连接池。真要严格做到"事务里不做 IO"，得把切分+向量化提到 begin 之前。
            async with SessionLocal() as db:
                async with db.begin():
                    saved, tokens = await ingest_text(
                        db, self.user_id, self.space_id, doc["source_name"], doc["content"]
                    )
            self.document_count += 1
            self.chunk_count += saved.chunk_count
            self.embedding_tokens += tokens
            logger.info(
                "[%d/%d] %s -> %d chunks, %d tokens",
                index,
                len(docs),
                doc["source_name"],
                saved.chunk_count,
                tokens,
            )

        return {
            "documents": self.document_count,
            "chunks": self.chunk_count,
            "embedding_tokens": self.embedding_tokens,
        }
