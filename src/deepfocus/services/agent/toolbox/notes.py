"""检索类工具：一级检索 + 二级展开。

两级检索（参考 `agentic-rag-for-dummies` 的 search_child → retrieve_parent）：
    1. `search_notes`：只给 top-k 原始命中，**不再无条件回填**（D6）
    2. `fetch_chunk_context`：模型判断片段不够时，按 chunk_id 展开相邻块
"""

from __future__ import annotations

import logging
import time

from deepfocus.core.exceptions import DbUnavailable, RetrievalDegraded, ToolArgsInvalid
from deepfocus.repositories import document_chunk_repo, document_repo, subject_repo
from deepfocus.services import document_service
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


    # ---------------- 笔记 CRUD（2026-11-28） ----------------
    # 和检索共用同一份语料：写入走 document_service.create_note（切分 + 向量化），
    # 所以写完立刻就能被 search_notes 搜到；删除同样是两表同事务。

    @staticmethod
    def _source_of(title: str) -> str:
        name = (title or "").strip()
        if not name:
            raise ToolArgsInvalid("标题不能为空")
        return name if name.lower().endswith(".md") else f"{name[:200]}.md"

    @staticmethod
    def _matching_sources(title: str, sources: list[str]) -> list[str]:
        """完整路径 / basename / 唯一后缀都可以匹配；歧义交给调用方报错。"""
        raw = (title or "").strip().replace("\\", "/")
        wanted = raw.removesuffix(".md").casefold()
        if not wanted:
            return []
        exact = f"{wanted}.md"
        out: list[str] = []
        for source in sources:
            norm = source.replace("\\", "/")
            low = norm.casefold()
            base = low.rsplit("/", 1)[-1]
            base_no_ext = base.removesuffix(".md")
            path_no_ext = low.removesuffix(".md")
            if low == exact or base_no_ext == wanted or path_no_ext.endswith("/" + wanted):
                out.append(norm)
        return sorted(set(out))

    async def _resolve_source(self, title: str) -> str:
        """把短标题解析成 source_name；找不到时返回原值，让调用方给 empty。"""
        exact = self._source_of(title)
        async with self._session() as db:
            docs = await document_repo.list_by_user(db, self._user_id, space_id=self._space_id)
        sources = [d.source_name for d in docs]
        if exact in sources:
            return exact
        matches = self._matching_sources(title, sources)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ToolArgsInvalid(
                "标题不唯一，请写完整路径：" + "；".join(matches[:5])
            )
        return exact

    async def list_notes(self, limit: int = 20) -> dict:
        """列当前空间的笔记（标题 / 块数 / 更新时间）。只读，不等价于检索。"""
        started = time.perf_counter()
        limit = max(1, min(int(limit), 50))
        args = {"limit": limit}
        try:
            async with self._session() as db:
                docs = await document_repo.list_by_user(db, self._user_id, space_id=self._space_id)
        except Exception as exc:  # noqa: BLE001
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("list_notes", args, result, started)
            return result

        notes = [
            {
                "title": d.source_name[:-3] if d.source_name.endswith(".md") else d.source_name,
                "chunks": d.chunk_count,
                "tokens": d.token_count,
                "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            }
            for d in docs[:limit]
        ]
        result = _ok(
            count=len(notes),
            total=len(docs),
            notes=notes,
            hint="这是笔记清单（按标题排序）。要看全文用 read_note；找内容用 search_notes。",
        )
        await self._trace("list_notes", args, result, started)
        return result

    async def note_exists(self, title: str) -> dict:
        """按标题**精确**查一篇笔记是否已存在（给任务验收用，不进模型工具目录）。

        为什么不能用 `list_notes` 判存在（2026-12-09 修）：
        它按 `source_name` 排序后截断（最多 50 条），空间文档一多，新写的笔记如果标题
        排序靠后就会"查不到" —— 于是验收报"笔记不存在"、触发一次无意义的修复，甚至走 fallback。
        """
        started = time.perf_counter()
        name = f"{(title or '').strip().removesuffix('.md')[:200]}.md"
        args = {"title": name}
        if not self._space_id:
            result = _denied(ToolArgsInvalid("没有空间上下文，查不了笔记"))
            await self._trace("note_exists", args, result, started)
            return result
        try:
            async with self._session() as db:
                row = await document_repo.get_by_source(db, self._user_id, self._space_id, name)
        except Exception as exc:  # noqa: BLE001
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("note_exists", args, result, started)
            return result
        result = _ok(exists=row is not None, title=name.removesuffix(".md"))
        await self._trace("note_exists", args, result, started)
        return result
        """按标题读一篇笔记的全文（截断到 max_chars）。"""
        started = time.perf_counter()
        max_chars = max(500, min(int(max_chars), 12000))
        args = {"title": title, "max_chars": max_chars}
        try:
            source = await self._resolve_source(title)
        except ToolArgsInvalid as exc:
            result = _denied(exc)
            await self._trace("read_note", args, result, started)
            return result

        try:
            async with self._session() as db:
                doc = await document_repo.get_with_text(db, self._user_id, self._space_id, source)
        except Exception as exc:  # noqa: BLE001
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("read_note", args, result, started)
            return result

        if doc is None:
            result = _empty(
                count=0,
                hint=f"没有《{source}》这篇。先用 list_notes 看现有标题，或者用 search_notes 找内容。",
            )
            await self._trace("read_note", args, result, started)
            return result

        text = doc.raw_text or ""
        clipped, truncated = _clip(text, max_chars)
        result = _ok(
            title=source[:-3] if source.endswith(".md") else source,
            chars=len(text),
            chunks=doc.chunk_count,
            content=clipped,
            truncated=truncated,
            hint="这是笔记原文。引用时说明是用户的笔记内容。",
        )
        await self._trace("read_note", args, result, started)
        return result

    async def note_meta(self, title: str) -> dict:
        """写/删之前的现状：存不存在、多少块、多少字。给确认卡用。"""
        try:
            source = await self._resolve_source(title)
        except ToolArgsInvalid:
            return {"exists": False, "chunks": 0, "chars": 0, "source_name": ""}
        async with self._session() as db:
            doc = await document_repo.get_with_text(db, self._user_id, self._space_id, source)
        if doc is None:
            return {"exists": False, "chunks": 0, "chars": 0, "source_name": source}
        return {
            "exists": True,
            "chunks": doc.chunk_count,
            "chars": len(doc.raw_text or ""),
            "source_name": source,
        }

    async def resolve_subject(self, subject: str | None) -> dict:
        """把用户说的科目名解析成当前空间里的 subject_id。

        空间是记忆边界：只查 `self._space_id`；找不到就返回可用科目，不跨空间猜。
        `subject` 为空 = 沿用当前对话的科目。
        """
        name = " ".join((subject or "").split())[:30]
        if not name:
            if self._subject_id is None:
                return {"id": None, "name": None}
            async with self._session() as db:
                row = await subject_repo.get_by_id(db, self._user_id, self._subject_id)
                if row is None or row.space_id != self._space_id:
                    raise ToolArgsInvalid("当前对话的科目已不存在，请重新选择科目")
                return {"id": row.id, "name": row.name}
        if not self._space_id:
            raise ToolArgsInvalid("没有空间上下文，无法选择科目")
        async with self._session() as db:
            row = await subject_repo.get_by_name(db, self._user_id, self._space_id, name)
            if row is not None:
                return {"id": row.id, "name": row.name}
            names = [
                s.name for s in await subject_repo.list_by_space(
                    db, self._user_id, self._space_id
                )
            ]
        raise ToolArgsInvalid(
            f"当前空间没有科目「{name}」。可用科目：{'、'.join(names) or '（无）'}"
        )

    async def _resolve_fixed(self, resolved: dict) -> dict:
        """确认卡上已经定下的科目，落库前再按 id 校验一次。

        为什么按 id 而不是按名字重查：确认期间科目可能被删除，或者被改名后又建了同名的新科目。
        按名字重查会把笔记写到"现在的同名科目"上，和用户点确认时看到的不是同一个。
        """
        sid = resolved.get("id")
        if sid is None:
            return {"id": None, "name": resolved.get("name")}
        async with self._session() as db:
            row = await subject_repo.get_by_id(db, self._user_id, sid)
            if row is None or row.space_id != self._space_id:
                raise ToolArgsInvalid("确认期间科目已被删除，本次写入已取消，请重新发起")
            return {"id": row.id, "name": row.name}

    async def write_note(
        self,
        title: str,
        content: str,
        subject: str | None = None,
        resolved: dict | None = None,
    ) -> dict:
        """新建或覆盖一篇笔记（按标题幂等），可指定当前空间内的其他科目。

        `resolved` = 确认卡之前解析好的 `{"id","name"}`；给了就按 id 校验并使用，
        不给才按 `subject` 名字现查（脚本/AI 直接调用工具盒的路径）。
        """
        started = time.perf_counter()
        args = {"title": title, "chars": len(content or ""), "subject": subject}
        denied = await self._deny_if_read_only("write_note", args, started)
        if denied:
            return denied
        try:
            source = self._source_of(title)
            if resolved is not None:
                target = await self._resolve_fixed(resolved)
            else:
                target = await self.resolve_subject(subject)
            async with self._session() as db:
                doc = await document_service.create_note(
                    db, self._user_id, self._space_id, source[:-3], content,
                    subject_id=target["id"],
                )
        except ToolArgsInvalid as exc:
            result = _denied(exc)
            await self._trace("write_note", args, result, started)
            return result
        except Exception as exc:  # noqa: BLE001
            logger.warning("write_note 落库失败", exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("write_note", args, result, started)
            return result

        result = _ok(
            title=source[:-3] if source.endswith(".md") else source,
            subject=target["name"],
            chunks=doc.chunk_count,
            chars=len(content or ""),
            hint="已写入并重建索引，下次检索就能搜到这篇。",
        )
        await self._trace("write_note", args, result, started)
        return result

    async def delete_note(self, title: str) -> dict:
        """删除一篇笔记（文档 + 分块同事务）。"""
        started = time.perf_counter()
        args = {"title": title}
        denied = await self._deny_if_read_only("delete_note", args, started)
        if denied:
            return denied
        try:
            source = self._source_of(title)
            async with self._session() as db:
                doc = await document_repo.get_by_source(db, self._user_id, self._space_id, source)
                if doc is None:
                    result = _empty(count=0, hint=f"没有《{source}》这篇，先 list_notes 确认标题。")
                    await self._trace("delete_note", args, result, started)
                    return result
                await document_service.delete_document(db, self._user_id, doc.id)
        except ToolArgsInvalid as exc:
            result = _denied(exc)
            await self._trace("delete_note", args, result, started)
            return result
        except Exception as exc:  # noqa: BLE001
            logger.warning("delete_note 失败", exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("delete_note", args, result, started)
            return result

        result = _ok(title=source[:-3] if source.endswith(".md") else source, deleted=True,
                     hint="已删除（文档和分块一起删）。")
        await self._trace("delete_note", args, result, started)
        return result
