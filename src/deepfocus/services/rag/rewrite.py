"""查询改写：把口语问题改写成更贴近笔记措辞的检索式。

为什么需要它（实测靶子）：
    73 条标注里 60 条正样本，其中 **8 条 top-6 里一条相关的都没有**：
    连接池耗尽 / LangSmith 运行管理 / Milvus nlist / ef_search / Parent Document
    Retriever / 工具调用 / 熔断机制 / GraphRAG 社区摘要 —— 全是 wave1 的**口语化提问**。
    这类失败不是排序问题（回填救不了），是**词汇鸿沟**：问题里的说法和笔记里的术语对不上，
    向量空间里也就拉不开距离。这正是查询改写的靶子。

为什么是「多查询合并」而不是「改写成一条」：
    改写有风险：改歪了会把本来能召回的题弄丢。多生成几路检索式、各自检索、
    按 chunk 去重合并（同一条取最高分），最坏情况等于没改 —— 因为原始查询那一路
    始终保留。这也让它比单条改写更容易验证：看召回涨没涨，不看"改写得好不好"。

为什么只在低分时触发：
    每次改写好几个检索式 + 一次 LLM 调用，延迟 1~2 秒，直接破 P95 阈值。
    只在"最高分 < 阈值"（≈本来就查不到）时才付这个钱，正常提问零成本。

开关（默认全关，不动现有行为）：
    RAG_REWRITE=1               生产链路启用
    RAG_REWRITE_TRIGGER=0.55    触发阈值（min_score=0.5，留一点余量）
    RAG_REWRITE_MAX_QUERIES=3   最多生成几路
"""

from __future__ import annotations

import logging
import os
import re

from langchain_core.messages import HumanMessage, SystemMessage

from deepfocus.agent.llm import get_chat_model
from deepfocus.agent.prompts import REWRITE_PROMPT
from deepfocus.services.rag.retrieval import search

logger = logging.getLogger(__name__)

REWRITE_ENABLED = os.getenv("RAG_REWRITE", "0") == "1"
REWRITE_TRIGGER = float(os.getenv("RAG_REWRITE_TRIGGER", "0.55"))
REWRITE_MAX_QUERIES = int(os.getenv("RAG_REWRITE_MAX_QUERIES", "3"))


def configure(enabled: bool | None = None, trigger: float | None = None) -> None:
    """给评测脚本用：不靠环境变量也能改开关（env 在 import 时就固化了）。"""
    global REWRITE_ENABLED, REWRITE_TRIGGER
    if enabled is not None:
        REWRITE_ENABLED = enabled
    if trigger is not None:
        REWRITE_TRIGGER = trigger


def _clean_lines(text: str) -> list[str]:
    """模型输出很脏：编号、项目符号、反引号、引号、多余说明都可能混进来。"""
    out: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip().strip("`").strip().strip('"').strip()
        line = re.sub(r"^[-*\d\.\)、]+\s*", "", line)  # "- " / "1. " / "1)" / "、" 前缀
        if not line or len(line) > 60:
            continue  # 太长的不像检索式，更像解释
        out.append(line)
    # 去重且保序
    seen: set[str] = set()
    uniq = [x for x in out if not (x in seen or seen.add(x))]
    return uniq[:REWRITE_MAX_QUERIES]


async def expand_queries(question: str, llm=None) -> list[str]:
    """生成额外的检索式（不含原问题）。任何异常都返回空列表 —— 改写失败不能拖垮检索。"""
    try:
        resp = await (llm or get_chat_model()).ainvoke(
            [SystemMessage(content=REWRITE_PROMPT), HumanMessage(content=question)]
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("查询改写失败，回退原问题: %s", exc)
        return []

    content = resp.content if isinstance(resp.content, str) else str(resp.content)
    return [q for q in _clean_lines(content) if q and q != question]


def _merge(lists: list[list[dict]], top_k: int) -> list[dict]:
    """按 chunk_id 去重合并，同一条保留最高分，最后按分数截断。"""
    best: dict[int, dict] = {}
    for chunks in lists:
        for c in chunks:
            cur = best.get(c["chunk_id"])
            if cur is None or c["score"] > cur["score"]:
                best[c["chunk_id"]] = c
    merged = sorted(best.values(), key=lambda c: c["score"], reverse=True)
    return merged[:top_k]


async def search_with_rewrite(
    db,
    user_id: int,
    question: str,
    top_k: int | None = None,
    min_score: float = 0.5,
    force: bool = False,
    space_id: int | None = None,
    llm=None,
) -> list[dict]:
    """先正常检索；最高分低于阈值时才改写重检，多路结果合并。

    force=True 强制改写（评测用来测上界），生产不用。
    """
    base = await search(db, user_id, question, top_k=top_k, min_score=min_score, space_id=space_id)

    if not force:
        if not REWRITE_ENABLED:
            return base
        best = max((c["score"] for c in base), default=0.0)
        if best >= REWRITE_TRIGGER:
            return base  # 已经查得够好，不花这笔钱

    variants = await expand_queries(question, llm=llm)
    if not variants:
        return base

    rounds = [base]
    for q in variants:
        try:
            rounds.append(
                await search(db, user_id, q, top_k=top_k, min_score=min_score, space_id=space_id)
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("改写检索失败，跳过这一路 %r: %s", q, exc)

    merged = _merge(rounds, top_k or len(rounds[0]) or 6)
    logger.info(
        "查询改写：原问题最高分 %.2f → 改写 %d 路 → 合并后 %d 条（最高 %.2f）",
        max((c["score"] for c in base), default=0.0),
        len(variants),
        len(merged),
        max((c["score"] for c in merged), default=0.0),
    )
    return merged
