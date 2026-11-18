from deepfocus.repositories import document_chunk_repo
from deepfocus.services.rag import embed_texts


async def search(db,user_id,query,top_k=4,min_score=0.5):
    # min_score 来自 5 问基线实测：相关问题 0.64~0.76，无关问题 0.24~0.33，
    # 中间 0.34~0.64 是真空区，0.5 落在正中间。
    # 不是"筛得准"，是让无关问题走"没资料"这条路，而不是硬塞四条噪音进 prompt。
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
            "heading": r.heading or "",   # heading 可空，缺省给空串免得拼 prompt 时出 None
            "content": r.content,
            "score": float(r.score),      # 可能是 Decimal，转成 float 方便排序和打印
        }
        for r in kept
    ]
