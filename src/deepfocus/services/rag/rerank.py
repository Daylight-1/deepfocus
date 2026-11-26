"""Rerank：用 cross-encoder 对已召回的候选重新排序。

为什么值得做（2026-11-25 按已有 per-case 数据算的 ceiling）：
    60 条正样本里，证据名次分布是 —— 已在 top-6 的 49 条、
    **在候选池 top-20 内但排 7~20 名的 7 条**、候选池里根本没有的 4 条。
    中间那 7 条就是 rerank 的靶子：**不用多召回任何东西，只要排序对了就能进 top-6**。
    理论上限 +11.7pp（chunkR@6 86.7% → 98.3%），比查询改写实测的 +1.6pp 大一个量级。

为什么不自己做模型：
    企业用的就是这类 cross-encoder（逐对打分，比 bi-encoder 的向量内积准）。
    走 DashScope 的 `gte-rerank-v2`，一次调用 300ms 量级，不用本地装 torch。

为什么失败要静默回退：
    rerank 是排序增强，不是召回。它挂了最多等于没排，不能把整轮对话降级成"没有资料"。

开关（默认关）：
    RAG_RERANK=1                生产启用
    RAG_RERANK_MODEL=gte-rerank-v2
    RAG_RERANK_CANDIDATES=20    先取多少候选再重排（要 ≥ 最终 top_k）
"""

from __future__ import annotations

import logging
import os

import httpx

from deepfocus.agent.prompts import RERANK_PROMPT
from deepfocus.core.config import get_settings
from deepfocus.services.rag.retrieval import TOP_K_DEFAULT, search

logger = logging.getLogger(__name__)

RERANK_ENABLED = os.getenv("RAG_RERANK", "0") == "1"
RERANK_MODEL = os.getenv("RAG_RERANK_MODEL", "gte-rerank-v2")
RERANK_CANDIDATES = int(os.getenv("RAG_RERANK_CANDIDATES", "20"))
RERANK_MAX_CHARS = int(os.getenv("RAG_RERANK_MAX_CHARS", "600"))  # 单条候选送给模型的最大长度

# 失败计数：静默回退是对的（不能因为排序挂了就整轮降级），但**必须留痕** ——
# 否则评测会出现"一半真重排、一半回退原序"的混跑数据，而且看不出来。
FAILED_CALLS = 0

# DashScope 的 rerank 走原生端点（不在 OpenAI compatible 那套 base_url 下）
_RERANK_PATH = "/api/v1/services/rerank/text-rerank/text-rerank"


def configure(enabled: bool | None = None, candidates: int | None = None) -> None:
    """给评测脚本用：env 在 import 时就固化了，命令行开关需要覆盖。"""
    global RERANK_ENABLED, RERANK_CANDIDATES
    if enabled is not None:
        RERANK_ENABLED = enabled
    if candidates is not None:
        RERANK_CANDIDATES = candidates

def _endpoint() -> str | None:
    """从 LLM_BASE_URL 推 scheme+host；不是 DashScope 就返回 None（功能自动降级）。"""
    base = get_settings().llm_base_url
    if "dashscope" not in base:
        return None
    parts = base.split("/")
    return f"{parts[0]}//{parts[2]}{_RERANK_PATH}"


async def rerank(query: str, chunks: list[dict], top_n: int | None = None) -> list[dict]:
    """按 cross-encoder 分数重排；任何失败都原样返回（附 warning）。"""
    if not chunks:
        return chunks

    url = _endpoint()
    if url is None:
        logger.warning("当前 LLM_BASE_URL 不是 DashScope，跳过 rerank")
        return chunks

    documents = [c["content"][:RERANK_MAX_CHARS] for c in chunks]
    body = {
        "model": RERANK_MODEL,
        "input": {"query": query, "documents": documents},
        "parameters": {"return_documents": False, "top_n": top_n or len(chunks)},
    }
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                url,
                json=body,
                headers={"Authorization": f"Bearer {get_settings().llm_api_key.get_secret_value()}"},
            )
        resp.raise_for_status()
        results = resp.json()["output"]["results"]
    except Exception as exc:  # noqa: BLE001
        logger.warning("rerank 失败，保留原顺序: %s", exc)
        return chunks

    # results 里 index 指回原列表位置；按 relevance_score 降序重排
    ordered = []
    for item in sorted(results, key=lambda x: x["relevance_score"], reverse=True):
        chunk = dict(chunks[item["index"]])
        chunk["rerank_score"] = float(item["relevance_score"])
        chunk["score_before_rerank"] = chunk["score"]
        ordered.append(chunk)
    return ordered


async def search_reranked(
    db,
    user_id: int,
    query: str,
    top_k: int | None = None,
    min_score: float = 0.5,
    candidates: int | None = None,
    force: bool = False,
    space_id: int | None = None,
    llm=None,
) -> list[dict]:
    """先多取候选，再 rerank，最后截 top_k。

    force=True 让评测脚本不受环境变量影响。
    """
    if not (RERANK_ENABLED or force):
        return await search(db, user_id, query, top_k=top_k, min_score=min_score, space_id=space_id)

    top_k = top_k or TOP_K_DEFAULT
    cand = candidates or max(RERANK_CANDIDATES, top_k)
    pool = await search(db, user_id, query, top_k=cand, min_score=min_score, space_id=space_id)
    if len(pool) <= 1:
        return pool[:top_k]

    reranked = await rerank(query, pool, top_n=len(pool))
    return reranked[:top_k]
# ---------------- 策略二：LLM 逐条判断"能不能回答" ----------------
# cross-encoder 优化的是「query 与 doc 的语义相关性」，而我们的失败是
# 「证据块能回答问题但排在后面」。两者口径不同 —— 交叉编码器会把"讲同一话题
# 但不含答案"的块排上来。LLM 排序可以直接下"能不能回答"的指令。

async def llm_rerank(query: str, chunks: list[dict], top_k: int = 6, llm=None) -> list[dict]:
    """让生成模型按"能否回答问题"排序；失败则原序返回。"""
    from langchain_core.messages import HumanMessage, SystemMessage

    from deepfocus.agent.llm import get_chat_model

    if len(chunks) <= 1:
        return chunks

    listing = "\n".join(f"[{i}] {c['content'][:300]}" for i, c in enumerate(chunks))
    try:
        resp = await (llm or get_chat_model()).ainvoke(
            [SystemMessage(content=RERANK_PROMPT), HumanMessage(content=f"问题：{query}\n\n候选片段：\n{listing}")]
        )
        text = (resp.content if isinstance(resp.content, str) else str(resp.content)).strip()
    except Exception as exc:  # noqa: BLE001
        global FAILED_CALLS
        FAILED_CALLS += 1
        logger.warning("LLM rerank 失败，保留原顺序: %s", exc)
        return chunks

    if "NONE" in text.upper():
        return chunks

    picked: list[int] = []
    for token in text.replace("\n", ",").split(","):
        token = "".join(ch for ch in token if ch.isdigit())
        if not token:
            continue
        idx = int(token)
        if 0 <= idx < len(chunks) and idx not in picked:
            picked.append(idx)
    if not picked:
        return chunks

    ordered = [dict(chunks[i]) for i in picked[:top_k]]
    rest = [dict(c) for i, c in enumerate(chunks) if i not in picked[:top_k]]
    return ordered + rest
