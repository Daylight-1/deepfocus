"""检索类工具：一级检索 + 二级展开。

两级检索（参考 `agentic-rag-for-dummies` 的 search_child → retrieve_parent）：
    1. `search_notes`：只给 top-k 原始命中，**不再无条件回填**（D6）
    2. `fetch_chunk_context`：模型判断片段不够时，按 chunk_id 展开相邻块
"""

from __future__ import annotations

import logging
import time

from deepfocus.core.exceptions import DbUnavailable, RetrievalDegraded, ToolArgsInvalid
from deepfocus.repositories import document_chunk_repo
from deepfocus.services.agent.toolbox.base import (
    FETCH_MAX_CHUNKS,
    BaseTools,
    _clip,
    _denied,
    _degraded,
    _empty,
    _ok,
)
from deepfocus.services.rag.rerank import RERANK_ENABLED, search_reranked
from deepfocus.services.rag.retrieval import fetch_section_siblings, pick_section_siblings
from deepfocus.services.rag.rewrite import search_with_rewrite

logger = logging.getLogger(__name__)


class NotesTools(BaseTools):
    """笔记检索。"""

    async def search_notes(self, query: str, top_k: int = 6) -> dict:
        """一级检索：向量召回 + 精排（若开启）。不做无条件回填。"""
        started = time.perf_counter()
        top_k = max(1, min(int(top_k), 8))      # 服务端再兜一次，不相信调用方
        args = {"query": query, "top_k": top_k}

        try:
            # 一次调用一个 session：检索（含 embedding/精排）跑完就还回池，不跨调用共享
            async with self._session() as db:
                # 与 chat_stream 走同一条链路：精排开就多取候选再重排，否则走原始检索
                if RERANK_ENABLED:
                    chunks = await search_reranked(
                        db, self._user_id, query, top_k=top_k,
                        space_id=self._space_id, llm=self._llm,
                    )
                else:
                    chunks = await search_with_rewrite(
                        db, self._user_id, query, top_k=top_k,
                        space_id=self._space_id, llm=self._llm,
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("search_notes 检索失败", exc_info=True)
            result = _degraded(RetrievalDegraded(f"{type(exc).__name__}: {exc}"))
            await self._trace("search_notes", args, result, started)
            return result

        if not chunks:
            result = _empty(
                count=0,
                chunks=[],
                hint=(
                    "用户的笔记里没有检索到相关内容。"
                    "如实说明笔记里没有这部分；如果确实知道，可以给通用答案，"
                    "但必须标明「这是通用知识、不是你的笔记内容」，不要挂笔记来源。"
                ),
            )
            await self._trace("search_notes", args, result, started)
            return result

        clipped_any = False
        items = []
        picked = chunks[:top_k]
        cites = await self._alloc_cites(len(picked))
        for c, cite in zip(picked, cites):
            content, clipped = _clip(c["content"])
            clipped_any = clipped_any or clipped
            items.append(
                {
                    "chunk_id": c["chunk_id"],
                    "cite": cite,
                    # ⭐ 编号直接写在正文开头（2026-11-26，实测）：光在字段里给 `cite: 3`，
                    #    模型经常不照着写角标；把 `[3]` 放在它要引用的那段文字前面，
                    #    它抄下来就是 [3] —— 和旧路径「prompt 里编号」同一个道理。
                    "content": f"[{cite}] {content}",
                    "source_name": c["source_name"],
                    "heading": c.get("heading") or "",
                    "score": round(float(c.get("score") or 0.0), 4),
                }
            )

        result = _ok(
            count=len(items),
            chunks=items,
            truncated=clipped_any,
            hint="每段正文开头的 [n] 就是它的引用编号：回答里引用这一段，就在句末写同一个 [n]。"
            "片段像半句话、缺上文时，用 fetch_chunk_context 展开它再回答。",
        )
        await self._trace("search_notes", args, result, started)
        return result

    async def fetch_chunk_context(self, chunk_id: int, window: int = 1) -> dict:
        """二级检索：把某个命中片段前后的内容补回来。"""
        started = time.perf_counter()
        args = {"chunk_id": chunk_id, "window": window}

        try:
            # 查块 + 取相邻块必须在同一个 session（两次查询是一组），但只在这段占用连接
            async with self._session() as db:
                row = await document_chunk_repo.get_by_id(
                    db, self._user_id, chunk_id, space_id=self._space_id
                )
                if row is None:
                    # 不存在 / 不属于当前用户 —— 两种表现一致，不泄露"这个 id 存在但不是你的"
                    result = _denied(ToolArgsInvalid("这个 chunk_id 不存在，或不属于当前用户"))
                    await self._trace("fetch_chunk_context", args, result, started)
                    return result

                hit = {
                    "chunk_id": row.id,
                    "source_name": row.source_name,
                    "chunk_index": row.chunk_index,
                    "heading": row.heading or "",
                }

                try:
                    siblings = await fetch_section_siblings(
                        db, self._user_id, hit, window=window, space_id=self._space_id
                    )
                    picked = pick_section_siblings(hit, siblings, {chunk_id}, cap=FETCH_MAX_CHUNKS)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("fetch_chunk_context 扩展失败", exc_info=True)
                    result = _degraded(RetrievalDegraded(f"{type(exc).__name__}: {exc}"))
                    await self._trace("fetch_chunk_context", args, result, started)
                    return result
        except Exception as exc:  # noqa: BLE001
            logger.warning("fetch_chunk_context 查块失败", exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("fetch_chunk_context", args, result, started)
            return result

        if not picked:
            result = _empty(
                chunk_id=chunk_id,
                count=0,
                chunks=[],
                hint="这块没有相邻内容，直接用原片段回答。",
            )
        else:
            clipped_any = False
            items = []
            cites = await self._alloc_cites(len(picked))
            for s, cite in zip(picked, cites):
                content, clipped = _clip(s["content"])
                clipped_any = clipped_any or clipped
                items.append(
                    {
                        "chunk_id": s["chunk_id"],
                        "cite": cite,
                        # 编号同 search_notes：写在正文开头，模型抄下来就是引用角标
                        "content": f"[{cite}] {content}",
                        # ⭐ 这三个字段是给"引用展示"用的（2026-11-26，P2）：
                        #   前端按 source_name 显示文件名、按 backfilled 标「同节补充」。
                        "source_name": s.get("source_name") or hit["source_name"],
                        "heading": s.get("heading") or "",
                        # ⚠️ 必须是 0.0，不能是 None：前端 `round(c["score"], 2)` 遇到 None 会抛异常，
                        #    整条 SSE 流就断在这一行（PITFALLS #8）。
                        "score": 0.0,
                        "backfilled": True,
                        "content": content,
                    }
                )
            result = _ok(
                chunk_id=chunk_id,
                count=len(items),
                chunks=items,
                truncated=clipped_any,
                hint="这些是「同节补充」的相邻段落；引用时同样写纯数字角标 [3]，数字取 cite 字段。",
            )

        await self._trace("fetch_chunk_context", args, result, started)
        return result