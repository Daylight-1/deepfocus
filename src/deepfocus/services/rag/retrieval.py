import os

from sqlalchemy import func, or_, select

from deepfocus.models.document_chunk import DocumentChunk
from deepfocus.repositories import document_chunk_repo
from deepfocus.services.rag import embed_texts

TOP_K_DEFAULT = int(os.getenv("RAG_TOP_K", "6"))

# ---- 按节回填（父子块）----
# 实验侧用标注锚点决定扩哪个命中，生产没有锚点 → 按名次盲扩：从 top-N 逐条捞同节兄弟块。
SECTION_EXPAND_ENABLED  = os.getenv("RAG_SECTION_EXPAND", "0") == "1"
SECTION_EXPAND_HITS     = int(os.getenv("RAG_SECTION_EXPAND_HITS", "2"))    # 从 top-N 扩
SECTION_EXPAND_TOTAL    = int(os.getenv("RAG_SECTION_EXPAND_TOTAL", "4"))   # 总共最多加几条
SECTION_EXPAND_PER_HIT  = int(os.getenv("RAG_SECTION_EXPAND_PER_HIT", "3")) # 单条命中最多加几条
SECTION_EXPAND_WINDOW   = int(os.getenv("RAG_SECTION_EXPAND_WINDOW", "3"))  # 索引兜底半径

async def search(db, user_id, query, top_k=None, min_score=0.5, space_id: int | None = None):
    # 关于 min_score=0.5（阈值本身是决策，数字随时会变，别写死历史值）：
    # 用它不是为了"筛得准"，而是为了让无关问题走「没资料」这条路，
    # 而不是硬塞几条噪音进 prompt。真正的分数分布看 docs/RAG_EVAL.md 的历史记录，
    # 当前口径以 eval/rag/baseline.json 为准。
    #
    # 关于 top_k=6：早期是 4，实测锚点题的 raw rank 会漏掉排第 5 的题，所以调到 6。
    # 具体数字看 ARCH §11；这里只记结论：k=4 会漏，k=6 更稳。
    top_k = top_k or TOP_K_DEFAULT
    #问题转向量
    vectors, _ = await embed_texts([query])
    rows = await document_chunk_repo.search_by_vector(
        db, user_id, vectors[0], top_k * 3, space_id=space_id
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

def section_prefix(heading: str | None) -> str:
    """把「A > B > C」截成「A > B」当节的标识。

    ⚠️ 少于两级返回空串，不要原样返回 heading：
    只有一级时（整篇只剩文档标题），LIKE '标题%' 会命中**整篇所有块**，
    等于给长文档随机塞三条噪音。这种块只能靠 chunk_index±window 兜底。
    """
    parts = [p.strip() for p in (heading or "").split(" > ") if p.strip()]
    return " > ".join(parts[:2]) if len(parts) >= 2 else ""


async def fetch_section_siblings(
    db, user_id: int, hit: dict, window: int = 3, space_id: int | None = None
) -> list[dict]:
    """同节（heading 前缀相同）∪ chunk_index±window 的兄弟块，不含命中块自己。

    两条路都要留：rag-002 的「①」被切分并进了上一节、heading 只剩文档标题，
    只能靠索引兜底捞回来。
    """
    hit_id, source_name, hit_index = hit.get("chunk_id"), hit.get("source_name"), hit.get("chunk_index")
    if hit_id is None or not source_name or hit_index is None:
        return []
    low, high = int(hit_index) - max(0, window), int(hit_index) + max(0, window)

    conditions = [DocumentChunk.chunk_index.between(low, high)]
    prefix = section_prefix(hit.get("heading"))
    if prefix:                      # ← 空串绝不能拼 like，那会命中整篇
        # 转义已处理：heading 里常有 `14_持久化` 这种下划线，`_` 在 LIKE 里是单字符通配，
        # 不转义会多捞一堆不相干的块。`%` 和 `\` 同理。
        escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(func.coalesce(DocumentChunk.heading, "").like(f"{escaped}%", escape="\\"))

    rows = (await db.execute(
        select(DocumentChunk.id, DocumentChunk.source_name, DocumentChunk.chunk_index,
               DocumentChunk.heading, DocumentChunk.content).where(
            DocumentChunk.user_id == user_id,
            DocumentChunk.source_name == source_name,
            *([DocumentChunk.space_id == space_id] if space_id is not None else []),
            DocumentChunk.id != hit_id,
            or_(*conditions),
        ).order_by(DocumentChunk.chunk_index)
    )).all()

    return [{"chunk_id": r.id, "source_name": r.source_name, "chunk_index": r.chunk_index,
             "heading": r.heading or "", "content": r.content} for r in rows]


def pick_section_siblings(hit: dict, siblings: list[dict], present_ids: set[int], cap: int) -> list[dict]:
    """从候选里挑最多 cap 个：离命中块越近越先要，同距离按 chunk_index 升序。"""
    if cap <= 0:
        return []

    hit_id = hit.get("chunk_id")
    hit_index = hit.get("chunk_index")
    scored: list[tuple[int, int, int, dict]] = []
    seen: set[int] = set()

    for sibling in siblings:
        chunk_id = sibling.get("chunk_id")
        if chunk_id is None or chunk_id == hit_id:
            continue
        if chunk_id in present_ids or chunk_id in seen:
            continue
        seen.add(chunk_id)

        chunk_index = sibling.get("chunk_index")
        if hit_index is None or chunk_index is None:
            distance = 10**9
            order = 10**9
        else:
            distance = abs(int(chunk_index) - int(hit_index))
            order = int(chunk_index)
        scored.append((distance, order, chunk_id, sibling))

    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in scored[:cap]]


async def backfill_sections(db, user_id: int, chunks: list[dict],
                            *, hits=None, total=None, per_hit=None, window=None) -> list[dict]:
    """给 top-N 命中补上同节兄弟块，追加在原始召回之后（不参与排名）。"""
    if not chunks:
        return chunks
    hits    = SECTION_EXPAND_HITS    if hits    is None else hits
    total   = SECTION_EXPAND_TOTAL   if total   is None else total
    per_hit = SECTION_EXPAND_PER_HIT if per_hit is None else per_hit
    window  = SECTION_EXPAND_WINDOW  if window  is None else window

    selected = chunks[:max(0, min(hits, len(chunks)))]
    # 预算分配：按名次优先（rank-first），前面的吃满再给后面的；
    # 不用 round-robin：名次越靠前越可信，预算摊薄等于给第 5 名也分资源。
    caps: list[int] = []
    remaining = max(0, total)
    for _ in selected:
        cap = min(max(0, per_hit), remaining)
        caps.append(cap)
        remaining -= cap

    present = {c["chunk_id"] for c in chunks}
    extra: list[dict] = []
    for hit, cap in zip(selected, caps):
        if cap <= 0:
            continue
        siblings = await fetch_section_siblings(db, user_id, hit, window)
        for s in pick_section_siblings(hit, siblings, present, cap):
            present.add(s["chunk_id"])
            # score 必须是 float：trace 里 round(score,4)、API 里 round(score,2)，
            # 给 None 会直接把这一轮请求打崩。
            extra.append({**s, "score": 0.0, "backfilled": True})
    return chunks + extra
