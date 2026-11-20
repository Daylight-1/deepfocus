import os

from sqlalchemy import select

from deepfocus.models.document_chunk import DocumentChunk
from deepfocus.repositories import document_chunk_repo
from deepfocus.services.rag import embed_texts


TOP_K_DEFAULT = int(os.getenv("RAG_TOP_K", "6"))


async def search(db,user_id,query,top_k=None,min_score=0.5):
    # min_score 来自 5 问基线实测：相关问题 0.64~0.76，无关问题 0.24~0.33，
    # 中间 0.34~0.64 是真空区，0.5 落在正中间。
    # 不是"筛得准"，是让无关问题走"没资料"这条路，而不是硬塞四条噪音进 prompt。
    #
    # top_k=6（2026-11-21 从 4 调上来）：实测锚点题 raw rank 分布是
    # [1×10, 2×5, 4, 5, 5, 71] —— 只取 4 条会漏掉排第 5 的两条。
    # Recall@4 84.2% → Recall@6 94.7%，代价是 precision 69.2% → 66.1%、token 约 +50%。
    top_k = top_k or TOP_K_DEFAULT
    #问题转向量
    vectors, _ = await embed_texts([query])
    rows = await document_chunk_repo.search_by_vector(
        db,user_id,vectors[0],top_k * 3
    )
    kept = [row for row in rows if row.score >= min_score][:top_k]
    return [
        {
            "chunk_id": r.id,
            "source_name": r.source_name,
            "chunk_index": r.chunk_index,
            "heading": r.heading or "",   # heading 可空，缺省给空串免得拼 prompt 时出 None
            "content": r.content,
            "score": float(r.score),      # 可能是 Decimal，转成 float 方便排序和打印
        }
        for r in kept
    ]


async def expand_neighbors(db, user_id: int, chunks: list[dict], max_total: int = 8) -> list[dict]:
    """给每条结果补上「同篇相邻块」（chunk_index ±1）

    解决的是「一个知识点被切成好几块，只给模型第一块」——比如 rag-019 的锚点
    就在 top-1 的下一块（idx 1 → 2），扩展一下模型才能看到完整那节。

    ⚠️ 扩进来的块 **不参与召回指标**（Recall/MRR 只认原始 top-k），
    它只影响「模型看到的上下文完不完整」。
    """
    if not chunks or len(chunks) >= max_total:
        return chunks

    seen = {c["chunk_id"] for c in chunks}
    extra: list[dict] = []
    for c in chunks:
        for delta in (-1, 1):
            if len(chunks) + len(extra) >= max_total:
                break
            want = c["chunk_index"] + delta
            if want < 1:
                continue
            row = (
                await db.execute(
                    select(
                        DocumentChunk.id,
                        DocumentChunk.source_name,
                        DocumentChunk.chunk_index,
                        DocumentChunk.heading,
                        DocumentChunk.content,
                    ).where(
                        DocumentChunk.user_id == user_id,
                        DocumentChunk.source_name == c["source_name"],
                        DocumentChunk.chunk_index == want,
                    )
                )
            ).first()
            if row is None or row.id in seen:
                continue
            seen.add(row.id)
            extra.append(
                {
                    "chunk_id": row.id,
                    "source_name": row.source_name,
                    "chunk_index": row.chunk_index,
                    "heading": row.heading or "",
                    "content": row.content,
                    # 邻居不是检索出来的，分数记 0，排序时永远排在原始结果之后
                    "score": 0.0,
                    "expanded": True,
                }
            )
    return chunks + extra
