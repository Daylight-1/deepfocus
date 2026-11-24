"""检索评测：文档级 + chunk 级 Recall@k + MRR@k

数据：eval/rag/datasets/rag-cases-v2.jsonl（一行一题）
输出：eval/rag/results/<日期>-<tag>-per-case.jsonl + <日期>-<tag>.json

三种判定，从粗到细：
  文档级  前 k 条里有没有来自「对的那篇文档」的       ← 老口径，会把同文档的错误段落算成命中
  chunk级 前 k 条里有没有包含「锚点」的那一段          ← 真口径，只有标了锚点的题才参与
  MRR     答案段排第几名，第 1 名得 1 分、第 2 名 0.5  ← 衡量"排得够不够靠前"

为什么要多取 FETCH_K=20 条：只取前 4 条的话，分不清「压根没召回」和「召回了但排在 5~20 名」，
而这两种的改法完全不同（前者调阈值/改写，后者调排序）。

用法：
    uv run python scripts/eval/check_retrieval.py
    uv run python scripts/eval/check_retrieval.py -v            # 打印每题召回明细
    uv run python scripts/eval/check_retrieval.py --tag pure-vector   # 标记本次实验名
"""

import argparse
import asyncio
import hashlib
import subprocess
import sys

# Windows 控制台默认 GBK：日志里出现 ⚠ 这类字符会抛 UnicodeEncodeError，
# 而且往往发生在"已经跑了一半"的时候（本次就踩到：重试日志把整场评测搞崩）。
# 统一降级成替换符，宁可少显示一个符号，也不要半路死掉。
sys.stdout.reconfigure(errors="replace")
import json
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import text

from deepfocus.core.config import get_rag_settings
from deepfocus.core.db import SessionLocal
from deepfocus.services.rag.rerank import configure as configure_rerank
from deepfocus.services.rag.rerank import llm_rerank, rerank
from deepfocus.services.rag.retrieval import backfill_sections, expand_neighbors, search
from deepfocus.services.rag.rewrite import configure as configure_rewrite
from deepfocus.services.rag.rewrite import search_with_rewrite

BASE = Path(__file__).resolve().parents[2]
DATASET = BASE / "eval" / "rag" / "datasets" / "rag-cases-v2.jsonl"
RESULTS_DIR = BASE / "eval" / "rag" / "results"

TOP_K = 6
K_EVAL = (4, 6)     # 判定同时报 @4 和 @6，方便看「多给 2 个位置」的效果
FETCH_K = 20
EXPAND_MAX = 8        # 相邻块扩展后，最多给模型几条
MIN_SCORE = 0.5
USER_ID = 1


def load_cases() -> list[dict]:
    if not DATASET.exists():
        raise SystemExit(f"标注集不存在：{DATASET}")
    cases = []
    for lineno, line in enumerate(DATASET.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            cases.append(json.loads(line))
        except json.JSONDecodeError as err:
            raise SystemExit(f"第 {lineno} 行不是合法 JSON：{err}") from err
    return cases


async def count_anchor_in_corpus(db, anchor: str) -> int:
    """锚点在整库出现多少个 chunk —— 为 0 说明标注错了，不是检索的问题"""
    row = await db.execute(
        text("select count(*) from df_document_chunk where user_id = :u and content like :p"),
        {"u": USER_ID, "p": f"%{anchor}%"},
    )
    return row.scalar() or 0


def dataset_fingerprint() -> dict:
    """让结果能追溯到「哪份卷子 + 哪版代码」—— 否则改了数据集，旧结果无法复现。"""
    sha = hashlib.sha256(DATASET.read_bytes()).hexdigest()[:16]
    try:
        git = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=BASE, stderr=subprocess.DEVNULL
        ).decode().strip()
    except Exception:  # noqa: BLE001
        git = "unknown"
    return {"file": DATASET.name, "sha256_16": sha, "git_commit": git}


def wilson_ci(hit: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson 95% 置信区间 —— 小样本下比正态近似靠谱（n<30 时必须用它）

    hit/n 这种比例，样本小的时候一条题就能翻 5 个点。
    把区间一起报出来，等于主动告诉读者"这个数有多少可信度"。
    """
    if total == 0:
        return None
    p = hit / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    margin = z * (p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5 / denom
    return (round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4))


def strip_heading(content: str, heading: str | None) -> str:
    """content 开头就是 heading（切分时把标题路径拼进去了），剥掉它再找锚点 ——
    否则标题里的词永远能命中，等于用标题冒充答案"""
    if heading and content.startswith(heading):
        return content[len(heading):]
    return content


def anchor_hit(chunk: dict, anchor: str | None, scope: str = "chunk",
               expected_heading: str | None = None) -> bool:
    """锚点是否命中这一块

    scope=chunk   锚点必须在**正文**里（先剥掉开头的标题路径）
    scope=section 允许在标题里命中，但必须是期望的那一节
    """
    if not anchor:
        return False
    if scope == "section":
        if expected_heading and expected_heading not in (chunk["heading"] or ""):
            return False
        return anchor in (chunk["heading"] or "") or anchor in chunk["content"]
    return anchor in strip_heading(chunk["content"], chunk["heading"])


def evidence_hits(chunks: list[dict], evidences: list[dict], k: int) -> list[int | None]:
    """每条 evidence 在 chunks 前 k 条里首次命中的名次（1 基），没命中返回 None。"""
    ranks: list[int | None] = []
    for ev in evidences:
        anchor = ev.get("anchor")
        scope = ev.get("anchor_scope", "chunk")
        expected_heading = ev.get("expected_heading")
        ranks.append(
            next(
                (
                    i
                    for i, c in enumerate(chunks[:k], 1)
                    if anchor_hit(c, anchor, scope, expected_heading)
                ),
                None,
            )
        )
    return ranks


def any_evidence_rank(chunks: list[dict], evidences: list[dict], k: int) -> int | None:
    """chunk 级召回的口径：**任一证据命中即算命中**，取最早的那个名次。

    2026-11-22 修正：以前只读 expected_chunks[0]（第一条证据），
    多证据题上会漏判「第 1 条没中、第 2 条中了」的情况。
    """
    ranks = [r for r in evidence_hits(chunks, evidences, k) if r is not None]
    return min(ranks) if ranks else None


def doc_rank_value(chunks: list[dict], expect: list[str]) -> int | None:
    """⭐ 多文档题必须「每个 expect 都命中」才算数 —— any() 会让只进一篇也算命中。

    返回最后一个被满足的位置（反映"什么时候凑齐"），任一 expect 找不到就返回 None。
    """
    if not expect:
        return None
    names = [c["source_name"] for c in chunks]
    ranks = []
    for e in expect:
        r = next((i for i, n in enumerate(names, 1) if e in n), None)
        if r is None:
            return None
        ranks.append(r)
    return max(ranks)


def adjacency_rate(chunks: list[dict]) -> float | None:
    """连贯性：把块按 (文档, 序号) 排好后，相邻两块是不是「同一篇且序号连续」。

    衡量的是「上下文是连续的一段，还是各处捞来的碎片」：
    - 1.0 = 完全连续的一整段，模型容易顺着读
    - 0.0 = 全是碎片，模型看到的是断开的句子

    分母是「相邻位置的个数」(n-1)，所以长序列不会因为中间隔着别的块被扣分：
    `[1,2,3]` 得分 1.0，而不是块对法的 2/3。

    ⚠️ 必须同时报两个口径，否则会误读：
    - `adjacency_at_6`    只算原始召回的前 6 条 → **检索本身**有多连贯
    - `adjacency_context` 算含按节回填的完整上下文 → **模型实际看到**的有多连贯
    两者差距就是回填补进来的连贯性；只看后者会把回填的功劳算到检索头上。
    """
    n = len(chunks)
    if n < 2:
        return None

    def order_key(c: dict) -> tuple[str, int]:
        idx = c.get("chunk_index")
        return (c.get("source_name") or "", idx if isinstance(idx, int) else 0)

    ordered = sorted(chunks, key=order_key)
    links = 0
    contiguous = 0
    for a, b in zip(ordered, ordered[1:]):
        links += 1
        if a.get("source_name") != b.get("source_name"):
            continue
        ia, ib = a.get("chunk_index"), b.get("chunk_index")
        if not isinstance(ia, int) or not isinstance(ib, int):
            continue
        if ib - ia == 1:                     # 已排序，连续必然是 +1
            contiguous += 1
    return round(contiguous / links, 4) if links else None


def pick_backfill_candidates(
    hit: dict,
    siblings: list[dict],
    present_ids: set[int],
    per_hit_cap: int,
) -> list[dict]:
    """从候选兄弟块里挑最多 per_hit_cap 个，按离命中块的距离排序。"""
    if per_hit_cap <= 0:
        return []
    hit_index = hit.get("chunk_index")
    scored: list[tuple[int, int, int, dict]] = []
    seen: set[int] = set()
    for sibling in siblings:
        chunk_id = sibling.get("chunk_id", sibling.get("id"))
        if chunk_id is None or chunk_id in present_ids or chunk_id in seen:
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
    return [item[3] for item in scored[:per_hit_cap]]


async def fetch_siblings(db, hit: dict, window: int = 3) -> list[dict]:
    """取同一节或 chunk_index 相邻的兄弟块（不含命中块自己）。"""
    hit_id = hit.get("chunk_id", hit.get("id"))
    source_name = hit.get("source_name")
    if hit_id is None or not source_name:
        return []

    heading = hit.get("heading") or ""
    parts = [part.strip() for part in heading.split(" > ") if part.strip()]
    prefix = " > ".join(parts[:2]) if len(parts) >= 2 else heading

    hit_index = hit.get("chunk_index")
    if hit_index is None:
        return []
    low = int(hit_index) - max(0, window)
    high = int(hit_index) + max(0, window)

    rows = (
        await db.execute(
            text(
                """
                select id, source_name, chunk_index, heading, content
                from df_document_chunk
                where user_id = :u
                  and source_name = :src
                  and id <> :hit_id
                  and (
                    coalesce(heading, '') like :prefix
                    or chunk_index between :low and :high
                  )
                order by chunk_index
                """
            ),
            {
                "u": USER_ID,
                "src": source_name,
                "hit_id": hit_id,
                "prefix": f"{prefix}%",
                "low": low,
                "high": high,
            },
        )
    ).mappings().all()

    return [
        {
            "id": row["id"],
            "chunk_id": row["id"],
            "source_name": row["source_name"],
            "chunk_index": row["chunk_index"],
            "heading": row["heading"],
            "content": row["content"],
            "score": None,
        }
        for row in rows
    ]


async def audit_anchor_uniqueness(db, cases: list[dict]) -> list[dict]:
    """标注 QA：每个锚点必须全库恰好出现 1 次。

    短锚点（4~8 字）容易在多个 chunk 里出现 —— 命中了错误 chunk 也算命中，
    是假阳性。过去只在失败后查 ==0，漏掉了"出现 2 次"的情况。
    """
    problems = []
    seen: set[str] = set()
    for case in cases:
        ec = (case.get("expected_chunks") or [{}])[0]
        a = ec.get("anchor")
        if not a or a in seen:
            continue
        seen.add(a)
        n = await count_anchor_in_corpus(db, a)
        if n != 1:
            problems.append({"case_id": case.get("id"), "anchor": a, "hits_in_corpus": n})
    return problems


async def evaluate_case(
    db,
    case: dict,
    verbose: bool,
    do_expand: bool = False,
    expand_mode: str = "off",
    expand_per_hit: int = 3,
    expand_total: int = 4,
    alloc: str = "round-robin",
    expand_window: int = 3,
    expand_select: str = "oracle",
    do_rewrite: bool = False,
    rewrite_force: bool = False,
    do_rerank: bool = False,
    do_rerank_llm: bool = False,
) -> dict:
    q = case["q"]
    expect = case.get("expect") or []
    ec = (case.get("expected_chunks") or [{}])[0] if case.get("expected_chunks") else {}
    anchor = ec.get("anchor")
    # chunk=锚点在正文（判定时剥掉标题）/ section=允许标题命中，但必须是期望那一节
    anchor_scope = ec.get("anchor_scope", "chunk")

    # 多取一些，好区分「没召回」和「排在后面」
    if do_rewrite:
        # 改写路径：只在低分触发（除非 force，force 用来测上界）
        chunks = await search_with_rewrite(
            db, USER_ID, q, top_k=FETCH_K, min_score=MIN_SCORE, force=rewrite_force
        )
    else:
        chunks = await search(db, USER_ID, q, top_k=FETCH_K, min_score=MIN_SCORE)

    if do_rerank:
        # 只重排、不改召回：候选池不变，看排序能不能把证据顶进 top-6
        chunks = await rerank(q, chunks, top_n=len(chunks))
    if do_rerank_llm:
        # 换口径：让 LLM 判"这段能不能回答问题"，而不是"话题相不相关"
        chunks = await llm_rerank(q, chunks, top_k=len(chunks))

    # 证据覆盖率：所有 expected_chunks 一起算
    # chunk_recall 的口径 = 任一证据命中（见 any_evidence_rank）
    evidences = case.get("expected_chunks") or []
    evidence_total = len(evidences)
    evidence_ranks = evidence_hits(chunks, evidences, FETCH_K)

    def anchor_rank_of(pos: int) -> int | None:
        """任一证据命中的最早名次（P1 修正：不再只看第一条证据）"""
        if not anchor:
            return None
        return any_evidence_rank(chunks, evidences, pos)

    doc_rank = doc_rank_value(chunks, expect)
    chunk_rank_k = anchor_rank_of(TOP_K)
    chunk_rank_all = anchor_rank_of(FETCH_K)

    top = chunks[:TOP_K]
    retrieved = [
        {
            "rank": r,
            "chunk_id": c["chunk_id"],
            "chunk_index": c["chunk_index"],   # 离线分析连贯性/断档距离要用，省得回查库
            "source_name": c["source_name"],
            "heading": c["heading"],
            "score": round(c["score"], 4),
            "matched_doc": bool(expect) and any(e in c["source_name"] for e in expect),
            "matched_anchor": any(
                anchor_hit(c, ev.get("anchor"), ev.get("anchor_scope", "chunk"), ev.get("expected_heading"))
                for ev in evidences
            ) if evidences else False,
        }
        for r, c in enumerate(top, 1)
    ]
    # 多样性：前 k 条来自几篇不同文档（1 = 全挤在同一篇，说明同篇挤占）
    diversity = len({c["source_name"] for c in top}) if top else 0
    # 上下文精度：前 k 条里有几条算相关（含锚点 或 来自期望文档）
    relevant = sum(1 for x in retrieved if x["matched_doc"] or x["matched_anchor"])
    precision = round(relevant / len(retrieved), 4) if retrieved else None

    # ---- 按节回填（父子块实验）----
    # 只把兄弟块追加到 top-K 后面，不替换原检索结果，也不参与 top-K 排名。
    selected_hits: list[tuple[int, dict]] = []
    if expand_select == "oracle" and expand_mode != "off" and evidences:
        mode_n = {"top1": 1, "top2": 2, "top3": 3}.get(expand_mode, 0)
        seen_hits: set[int] = set()
        for rank, chunk in enumerate(top, 1):
            if chunk["chunk_id"] in seen_hits:
                continue
            if any(
                anchor_hit(
                    chunk,
                    ev.get("anchor"),
                    ev.get("anchor_scope", "chunk"),
                    ev.get("expected_heading"),
                )
                for ev in evidences
            ):
                selected_hits.append((rank, chunk))
                seen_hits.add(chunk["chunk_id"])
                if len(selected_hits) >= mode_n:
                    break

    backfill_raw: list[dict] = []
    backfill_ui: list[dict] = []
    if expand_select == "blind" and expand_mode != "off" and top:
        # 盲扩：直接调生产版 backfill_sections，按名次扩、不看标注锚点 ——
        # 这才是线上真实行为，也避免「测的实现」和「跑的实现」各写一份走样。
        mode_n = {"top1": 1, "top2": 2, "top3": 3}.get(expand_mode, 0)
        aug = await backfill_sections(
            db,
            USER_ID,
            top,
            hits=mode_n,
            total=expand_total,
            per_hit=expand_per_hit,
            window=expand_window,
        )
        backfill_raw = list(aug[len(top):])
        backfill_ui = [
            {
                "rank": None,
                "chunk_id": s["chunk_id"],
                "chunk_index": s.get("chunk_index"),
                "source_name": s["source_name"],
                "heading": s["heading"],
                "score": None,
                "matched_doc": bool(expect) and any(e in s["source_name"] for e in expect),
                "matched_anchor": any(
                    anchor_hit(
                        s,
                        ev.get("anchor"),
                        ev.get("anchor_scope", "chunk"),
                        ev.get("expected_heading"),
                    )
                    for ev in evidences
                ) if evidences else False,
                "backfilled": True,
                "from_hit_rank": None,
            }
            for s in backfill_raw
        ]
    elif selected_hits:
        n = len(selected_hits)
        total = max(0, expand_total)
        per_hit = max(0, expand_per_hit)
        if alloc == "rank-first":
            caps: list[int] = []
            remaining = total
            for _ in range(n):
                cap = min(per_hit, remaining)
                caps.append(cap)
                remaining -= cap
        else:
            base = total // n
            remainder = total % n
            caps = [min(per_hit, base + (1 if i < remainder else 0)) for i in range(n)]

        present_ids = {c["chunk_id"] for c in top}
        for (hit_rank, hit_chunk), cap in zip(selected_hits, caps):
            if cap <= 0:
                continue
            siblings = await fetch_siblings(db, hit_chunk, window=expand_window)
            picks = pick_backfill_candidates(hit_chunk, siblings, present_ids, cap)
            for sibling in picks:
                present_ids.add(sibling["chunk_id"])
                backfill_raw.append(sibling)
                backfill_ui.append(
                    {
                        "rank": None,
                        "chunk_id": sibling["chunk_id"],
                        "chunk_index": sibling.get("chunk_index"),
                        "source_name": sibling["source_name"],
                        "heading": sibling["heading"],
                        "score": None,
                        "matched_doc": bool(expect)
                        and any(e in sibling["source_name"] for e in expect),
                        "matched_anchor": any(
                            anchor_hit(
                                sibling,
                                ev.get("anchor"),
                                ev.get("anchor_scope", "chunk"),
                                ev.get("expected_heading"),
                            )
                            for ev in evidences
                        ) if evidences else False,
                        "backfilled": True,
                        "from_hit_rank": hit_rank,
                    }
                )

    context = top + backfill_raw
    # k 只截断「原检索结果」；回填块一律算已进入上下文。
    context_by_k = {k: chunks[:k] + backfill_raw for k in K_EVAL}
    context_hit_counts = {
        k: sum(
            rank is not None
            for rank in evidence_hits(context_by_k[k], evidences, len(context_by_k[k]))
        )
        for k in K_EVAL
    }
    context_hit_any = {
        k: any_evidence_rank(context_by_k[k], evidences, len(context_by_k[k]))
        for k in K_EVAL
    }
    evidence_coverage = {
        k: (round(context_hit_counts[k] / evidence_total, 4) if evidence_total else None)
        for k in K_EVAL
    }
    evidence_all_hit = {
        k: (1 if context_hit_counts[k] == evidence_total else 0) if evidence_total else None
        for k in K_EVAL
    }
    context_chunks = len(context)
    context_chars = sum(len(c.get("content") or "") for c in context)
    retrieved = retrieved + backfill_ui

    # 上下文完整性：补上同篇邻居后，答案段在不在。
    # 默认关（--expand 才开）：2026-11-20 实测只救回 1 条（rag-019），
    # 但所有题的上下文翻一倍、负样本噪音也翻一倍，性价比不成立。
    if do_expand and anchor:
        expanded = await expand_neighbors(db, USER_ID, top, max_total=EXPAND_MAX)
        in_ctx = any_evidence_rank(expanded, evidences, len(expanded)) is not None
    else:
        expanded = top
        in_ctx = None

    result = {
        "case_id": case.get("id"),
        "question": q,
        "query_type": case.get("query_type"),
        "difficulty": case.get("difficulty"),
        "irrelevant": bool(case.get("irrelevant")),
        "negative_tier": case.get("negative_tier"),
        "has_anchor": bool(anchor),
        "anchor": anchor,
        "anchor_scope": anchor_scope if anchor else None,
        "retrieved": retrieved,
        "diversity": diversity,
        "context_precision": precision,
        "answer_in_context": in_ctx,
        "context_size": len(expanded),
        "context_chunks": context_chunks,
        "context_chars": context_chars,
        # 连贯性双口径：只看原始 top-k 是「检索本身有多连贯」，
        # 含回填是「模型实际看到的有多连贯」，两者差距 = 回填补的连贯性
        "adjacency_at_6": adjacency_rate(top),
        "adjacency_context": adjacency_rate(context),
        "doc_rank": doc_rank,
        "chunk_rank": chunk_rank_all,
        "evidence_total": evidence_total,
        "evidence_hit_at_4": context_hit_counts[4],
        "evidence_hit_at_6": context_hit_counts[6],
        "coverage_at_4": evidence_coverage[4],
        "coverage_at_6": evidence_coverage[6],
        "all_hit_at_4": evidence_all_hit[4],
        "all_hit_at_6": evidence_all_hit[6],
        "evidence_ranks": evidence_ranks,
        "failure_reason": None,
        "root_cause": None,
    }

    def infer_root_cause(failure_reason: str) -> str | None:
        """现象和原因分开记：failure_reason 是看到的，root_cause 是推断的。
        只有两种能全自动，其余留 None 等人工确认。"""
        if failure_reason == "anchor_not_in_corpus":
            return "annotation"          # 锚点库里根本没有 → 标注错了
        if not chunks:
            return "threshold"           # 一条都没召回 → 阈值/表达差异
        # 前 k 条全来自同一篇，且题目本需要多篇 → 同篇挤占
        if len(expect) >= 2 and diversity == 1:
            return "diversity"
        return None                       # semantic_collision / chunk_split 要人看

    # ---- 负样本：期望一条都不召回 ----
    if case.get("irrelevant"):
        result["doc_recall_at_k"] = None
        result["chunk_recall_at_k"] = None
        result["rr"] = None
        if chunks:
            result["failure_reason"] = "all_irrelevant"
            result["root_cause"] = "threshold"   # 不该召回却召回了
        return result

    # ---- 正样本 ----
    for k in K_EVAL:
        result[f"doc_recall_at_{k}"] = 1 if (doc_rank is not None and doc_rank <= k) else 0
    doc_hit = doc_rank is not None and doc_rank <= TOP_K
    result["doc_recall_at_k"] = result[f"doc_recall_at_{TOP_K}"]

    if anchor:
        for k in K_EVAL:
            result[f"chunk_recall_at_{k}"] = 1 if context_hit_any[k] is not None else 0
        hit = context_hit_counts[TOP_K] > 0
        result["chunk_recall_at_k"] = result[f"chunk_recall_at_{TOP_K}"]
        result["rr"] = round(1.0 / chunk_rank_k, 4) if chunk_rank_k is not None else 0.0
        if not hit:
            # 多证据时逐个查：任一锚点在库里找不到，就说明标注本身有问题
            counts = [
                await count_anchor_in_corpus(db, ev.get("anchor"))
                for ev in evidences if ev.get("anchor")
            ]
            if any(n == 0 for n in counts):
                result["failure_reason"] = "anchor_not_in_corpus"
            elif chunk_rank_all is not None:
                result["failure_reason"] = "ranked_below_k"
            elif doc_hit:
                result["failure_reason"] = "doc_recalled_anchor_missed"
            else:
                result["failure_reason"] = "no_recall"
        elif not doc_hit:
            # 锚点命中了，但文档级没达标 —— 典型是多文档题只进了一篇（rag-031）。
            # 不记的话，失败清单会漏掉这条，归因就少一类。
            result["failure_reason"] = "doc_not_in_topk"
            result["root_cause"] = "diversity"
    else:
        # 没标锚点，只能做文档级
        result["chunk_recall_at_k"] = None
        result["rr"] = None
        if not doc_hit:
            # 有召回但都不是对的那篇 → 文档级失败；一条都没有 → 压根没召回
            result["failure_reason"] = "doc_not_in_topk" if chunks else "no_recall"
        result["anchor"] = None

    if result["failure_reason"]:
        result["root_cause"] = infer_root_cause(result["failure_reason"])

    if verbose:
        flag = "OK " if (result["chunk_recall_at_k"] == 1 or (anchor is None and doc_hit)) else "XX "
        print(f"[{result['case_id']}] {flag} doc#{doc_rank} chunk#{chunk_rank_all}  {q}")
        for c in result["retrieved"]:
            mark = "*" if c["matched_anchor"] else ("~" if c["matched_doc"] else " ")
            rank = c["rank"] if c["rank"] is not None else "-"
            score = f"{c['score']:.4f}" if c["score"] is not None else "backfill"
            print(
                f"      {rank}. {score} {mark} "
                f"{c['source_name'].split('/')[-1][:32]:<32} | {(c['heading'] or '')[:30]}"
            )
    return result


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--tag", default="pure-vector", help="本次实验名，用于结果文件名")
    parser.add_argument("--expand", action="store_true",
                        help="开启相邻块扩展（实验过：只救回 1 条但成本翻倍，默认关）")
    parser.add_argument("--expand-mode", choices=["off", "top1", "top2", "top3"], default="off",
                        help="按节回填：off / top1 / top2 / top3")
    parser.add_argument("--expand-per-hit", type=int, default=3,
                        help="每个命中块最多回填几个兄弟块")
    parser.add_argument("--expand-total", type=int, default=4,
                        help="回填总数上限")
    parser.add_argument("--expand-alloc", choices=["round-robin", "rank-first"], default="round-robin",
                        help="回填名额分配策略")
    parser.add_argument("--expand-window", type=int, default=3,
                        help="chunk_index 相邻窗口")
    parser.add_argument("--rerank-llm", action="store_true",
                        help="用 LLM 按能否回答问题做 listwise 重排（生成模型，慢）")
    parser.add_argument("--rerank", action="store_true",
                        help="对候选池做 cross-encoder 重排（DashScope gte-rerank-v2）")
    parser.add_argument("--rewrite", action="store_true",
                        help="启用查询改写（低分才触发）")
    parser.add_argument("--rewrite-force", action="store_true",
                        help="强制对每题改写（测上界用，配合 --rewrite）")
    parser.add_argument("--expand-select", choices=["oracle", "blind"], default="oracle",
                        help="回填起点怎么选：oracle=用标注锚点（历史口径）/ blind=按名次（生产口径）")
    args = parser.parse_args()
    # 环境变量在 import 时就固化了，这里按命令行开关覆盖（评测专用）
    configure_rewrite(enabled=args.rewrite or args.rewrite_force)
    configure_rerank(enabled=args.rerank)

    cases = load_cases()
    run_id = f"{date.today().isoformat()}-{args.tag}"

    results: list[dict] = []
    async with SessionLocal() as db:
        # 标注 QA：先查锚点唯一性，问题写进汇总，不阻断评测
        anchor_problems = await audit_anchor_uniqueness(db, cases)
        if anchor_problems:
            print(f"[warn] 锚点唯一性校验：{len(anchor_problems)} 条不唯一（详见汇总 anchor_audit）")
        # 单题重试：一次 API 抖动不该让整场评测全废。
        # 注意**不跳过失败题** —— 跳过会改变分母，指标就不可比了。
        async def evaluate_with_retry(case: dict, attempts: int = 3):
            last: Exception | None = None
            for i in range(attempts):
                try:
                    return await evaluate_case(
                        db,
                        case,
                        args.verbose,
                        args.expand,
                        args.expand_mode,
                        args.expand_per_hit,
                        args.expand_total,
                        args.expand_alloc,
                        args.expand_window,
                        args.expand_select,
                        args.rewrite,
                        args.rewrite_force,
                        args.rerank,
                        args.rerank_llm,
                    )
                except Exception as exc:  # noqa: BLE001
                    last = exc
                    wait = 2 * (i + 1)
                    print(
                        f"[retry] {case['id']} 第 {i + 1} 次失败"
                        f"（{type(exc).__name__}: {str(exc)[:80]}），{wait}s 后重试"
                    )
                    await asyncio.sleep(wait)
            raise RuntimeError(f"{case['id']} 重试 {attempts} 次仍失败") from last

        # 逐题落盘：欠费/额度耗尽会把整场跑挂掉，不能只在最后写一次。
        _runs = Path(__file__).resolve().parents[2] / "eval" / "rag" / "results" / "runs" / run_id[:10]
        _runs.mkdir(parents=True, exist_ok=True)
        partial = _runs / f"{run_id}-per-case.partial.jsonl"
        partial.write_text("", encoding="utf-8")
        for case in cases:
            row = await evaluate_with_retry(case)
            results.append(row)
            with partial.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    from deepfocus.services.rag import rerank as _rerank_mod
    if _rerank_mod.FAILED_CALLS:
        print(f"[warn] rerank 调用失败 {_rerank_mod.FAILED_CALLS} 次（已回退原序，结果可能被污染）")

    pos = [r for r in results if not r["irrelevant"]]
    neg = [r for r in results if r["irrelevant"]]
    with_anchor = [r for r in pos if r["has_anchor"]]
    with_evidence = [r for r in pos if r["evidence_total"] > 0]

    coverage_avg = {
        k: (
            round(
                sum(r[f"coverage_at_{k}"] for r in with_evidence if r[f"coverage_at_{k}"] is not None)
                / len(with_evidence),
                4,
            )
            if with_evidence
            else None
        )
        for k in K_EVAL
    }
    all_hit_counts = {
        k: sum(1 for r in with_evidence if r[f"all_hit_at_{k}"] == 1)
        for k in K_EVAL
    }
    all_hit_rates = {
        k: (round(all_hit_counts[k] / len(with_evidence), 4) if with_evidence else None)
        for k in K_EVAL
    }

    doc_hits = {k: sum(1 for r in pos if r.get(f"doc_recall_at_{k}") == 1) for k in K_EVAL}
    chunk_hits = {k: sum(1 for r in with_anchor if r.get(f"chunk_recall_at_{k}") == 1) for k in K_EVAL}
    doc_top1 = sum(1 for r in pos if r["doc_rank"] == 1)
    chunk_top1 = sum(1 for r in with_anchor if r["chunk_rank"] == 1)
    mrr = (sum(r["rr"] for r in with_anchor) / len(with_anchor)) if with_anchor else 0.0
    filtered = sum(1 for r in neg if r["failure_reason"] is None)
    # 分档：cross_domain（跨领域）/ in_domain（域内没写）—— 旧版叫 A_unrelated / B_near_miss
    neg_a = [r for r in neg if r["negative_tier"] in ("cross_domain", "A_unrelated")]
    neg_b = [r for r in neg if r["negative_tier"] in ("in_domain", "B_near_miss")]
    filt_a = sum(1 for r in neg_a if r["failure_reason"] is None)
    filt_b = sum(1 for r in neg_b if r["failure_reason"] is None)
    # 多样性 / 上下文精度（只统计正样本）
    div_avg = round(sum(r["diversity"] for r in pos) / len(pos), 4) if pos else None
    prec_vals = [r["context_precision"] for r in pos if r["context_precision"] is not None]
    prec_avg = round(sum(prec_vals) / len(prec_vals), 4) if prec_vals else None
    # 上下文完整性（只算有锚点的题）
    # None = 没开扩展（不适用），不能当 0 算 —— 否则显示成"0% 覆盖"，会误读
    ctx_vals = [1 if r["answer_in_context"] else 0 for r in with_anchor if r["answer_in_context"] is not None]
    ctx_rate = round(sum(ctx_vals) / len(ctx_vals), 4) if ctx_vals else None
    ctx_size = round(sum(r["context_size"] for r in pos) / len(pos), 2) if pos else None
    ctx_chunks_avg = round(sum(r["context_chunks"] for r in pos) / len(pos), 2) if pos else None
    ctx_chars_avg = round(sum(r["context_chars"] for r in pos) / len(pos), 2) if pos else None
    # 连贯性双口径（只对有块的题平均，空召回的题不参与）
    adj_k_vals = [r["adjacency_at_6"] for r in pos if r.get("adjacency_at_6") is not None]
    adj_ctx_vals = [r["adjacency_context"] for r in pos if r.get("adjacency_context") is not None]
    adj_k_avg = round(sum(adj_k_vals) / len(adj_k_vals), 4) if adj_k_vals else None
    adj_ctx_avg = round(sum(adj_ctx_vals) / len(adj_ctx_vals), 4) if adj_ctx_vals else None

    metrics = {
        "document_recall_at_4": round(doc_hits[4] / len(pos), 4) if pos else None,
        "document_recall_at_6": round(doc_hits[6] / len(pos), 4) if pos else None,
        "document_recall_at_k": round(doc_hits[TOP_K] / len(pos), 4) if pos else None,
        "document_top1_rate": round(doc_top1 / len(pos), 4) if pos else None,
        "chunk_recall_at_4": round(chunk_hits[4] / len(with_anchor), 4) if with_anchor else None,
        "chunk_recall_at_6": round(chunk_hits[6] / len(with_anchor), 4) if with_anchor else None,
        "chunk_recall_at_k": round(chunk_hits[TOP_K] / len(with_anchor), 4) if with_anchor else None,
        "chunk_coverage_at_4": coverage_avg[4],
        "chunk_coverage_at_6": coverage_avg[6],
        "chunk_all_hit_at_4": all_hit_rates[4],
        "chunk_all_hit_at_6": all_hit_rates[6],
        "chunk_top1_rate": round(chunk_top1 / len(with_anchor), 4) if with_anchor else None,
        "mrr_at_k": round(mrr, 4) if with_anchor else None,
        "negative_filter_rate": round(filtered / len(neg), 4) if neg else None,
        "negative_filter_rate_cross_domain": round(filt_a / len(neg_a), 4) if neg_a else None,
        "negative_filter_rate_in_domain": round(filt_b / len(neg_b), 4) if neg_b else None,
        "diversity_avg": div_avg,
        "context_precision_avg": prec_avg,
        "answer_in_context_rate": ctx_rate,
        "avg_context_size": ctx_size,
        "avg_context_chunks": ctx_chunks_avg,
        "avg_context_chars": ctx_chars_avg,
        "adjacency_at_6": adj_k_avg,
        "adjacency_context": adj_ctx_avg,
    }

    # ⭐ 每个「命中率」类指标配 Wilson 95% CI。
    # 这些不是比例（MRR / diversity / precision / token）的不算 —— 它们没有"命中数/分母"的语义。
    counts = {
        "document_recall_at_4": (doc_hits[4], len(pos)),
        "document_recall_at_6": (doc_hits[6], len(pos)),
        "document_top1_rate": (doc_top1, len(pos)),
        "chunk_recall_at_4": (chunk_hits[4], len(with_anchor)),
        "chunk_recall_at_6": (chunk_hits[6], len(with_anchor)),
        "chunk_all_hit_at_4": (all_hit_counts[4], len(with_evidence)),
        "chunk_all_hit_at_6": (all_hit_counts[6], len(with_evidence)),
        "chunk_top1_rate": (chunk_top1, len(with_anchor)),
        "negative_filter_rate": (filtered, len(neg)),
        "negative_filter_rate_cross_domain": (filt_a, len(neg_a)),
        "negative_filter_rate_in_domain": (filt_b, len(neg_b)),
    }
    if ctx_vals:
        counts["answer_in_context_rate"] = (sum(ctx_vals), len(ctx_vals))
    metrics_ci95 = {name: wilson_ci(hit, total) for name, (hit, total) in counts.items() if total}

    failures = [
        {
            "case_id": r["case_id"],
            "question": r["question"],
            "reason": r["failure_reason"],
            "root_cause": r["root_cause"],
        }
        for r in results
        if r["failure_reason"]
    ]

    # ---- 终端汇报 ----
    print("\n" + "=" * 62)
    print(f"run: {run_id}")
    print(f"数据: {DATASET.name}   配置: top_k={TOP_K} (取 {FETCH_K} 条判断排名) min_score={MIN_SCORE}")
    print("-" * 62)
    if pos:
        for k in K_EVAL:
            print(
                f"文档级 Recall@{k}      = {doc_hits[k]}/{len(pos)}"
                f"  ({metrics[f'document_recall_at_{k}'] * 100:.1f}%)"
            )
        print(
            f"文档级 Top-1          = {doc_top1}/{len(pos)}"
            f"  ({metrics['document_top1_rate'] * 100:.1f}%)   ← 第一段就来自对的文档"
        )
    if with_anchor:
        for k in K_EVAL:
            print(
                f"chunk 级 Recall@{k}     = {chunk_hits[k]}/{len(with_anchor)}  "
                f"({metrics[f'chunk_recall_at_{k}'] * 100:.1f}%)"
            )
            print(
                f"chunk 级 Coverage@{k}   = {metrics[f'chunk_coverage_at_{k}'] * 100:.1f}%  "
                f"← 平均命中证据数 / 证据总数"
            )
            print(
                f"chunk 级 AllHit@{k}     = {all_hit_counts[k]}/{len(with_evidence)}  "
                f"({metrics[f'chunk_all_hit_at_{k}'] * 100:.1f}%)  ← 全部证据都进前 {k}"
            )
        print(
            f"chunk 级 Top-1        = {chunk_top1}/{len(with_anchor)}"
            f"  ({metrics['chunk_top1_rate'] * 100:.1f}%)   ← 第一段就是答案"
        )
        print(f"MRR@{TOP_K}           = {metrics['mrr_at_k']:.4f}")
    else:
        print("chunk 级：没有题标锚点，跳过")
    if neg_a:
        print(
            f"负样本 跨领域（cross_domain）= {filt_a}/{len(neg_a)}"
            f"  ({metrics['negative_filter_rate_cross_domain'] * 100:.1f}%)"
        )
    if neg_b:
        print(
            f"负样本 域内没写（in_domain）  = {filt_b}/{len(neg_b)}"
            f"  ({metrics['negative_filter_rate_in_domain'] * 100:.1f}%)   ← 真实拒答能力"
        )
    # headline 指标的 Wilson 区间 —— 小样本下一条题翻 5 个点，别把点估计当定论
    print("\n" + "-" * 62)
    print("Wilson 95% CI（样本小，一条题约 5 个百分点，务必看区间）：")
    for key, label in (
        ("document_recall_at_6", "文档级 Recall@6"),
        ("chunk_recall_at_6", "chunk 级 Recall@6"),
        ("chunk_all_hit_at_6", "chunk 级 AllHit@6"),
        ("negative_filter_rate_in_domain", "域内负样本过滤"),
    ):
        ci = metrics_ci95.get(key)
        if ci:
            print(f"  {label:<22} {metrics[key] * 100:5.1f}%  [{ci[0] * 100:.1f}%, {ci[1] * 100:.1f}%]")

    if div_avg is not None:
        print(f"多样性 diversity      = {div_avg:.2f} 篇/题   ← 1.0 表示前 {TOP_K} 条全来自同一篇")
    if prec_avg is not None:
        print(f"上下文精度 precision  = {prec_avg * 100:.1f}%   ← 前 {TOP_K} 条里相关的占比（分母是 TOP_K，不是 4）")
    if ctx_rate is not None:
        print(f"上下文完整性 in_ctx   = {sum(ctx_vals)}/{len(ctx_vals)}  ({ctx_rate * 100:.1f}%)   "
              f"← 补上邻居后答案段在不在（不参与召回）")
        print(f"平均上下文条数        = {ctx_size} 条   ← 原始 4 条 + 扩展的邻居")
    if ctx_chunks_avg is not None:
        print(f"平均上下文条数(含回填) = {ctx_chunks_avg} 条")
        print(f"平均上下文字符数       = {ctx_chars_avg}")
    if adj_k_avg is not None:
        print(f"连贯性 adjacency@6     = {adj_k_avg * 100:.1f}%   ← 原始前 6 条排好后，「序号连续」的相邻位置占比")
    if adj_ctx_avg is not None:
        print(f"连贯性 adjacency(含回填) = {adj_ctx_avg * 100:.1f}%   ← 模型实际看到的上下文有多连续")
    print(f"未标锚点（只做文档级） = {len(pos) - len(with_anchor)} 条")

    if failures:
        print(f"\n未通过 {len(failures)} 条（现象 → 原因）：")
        by_reason: dict[str, list[str]] = {}
        for f in failures:
            key = f["reason"] + (f"  [{f['root_cause']}]" if f["root_cause"] else "")
            by_reason.setdefault(key, []).append(f["case_id"])
        for reason, ids in sorted(by_reason.items(), key=lambda kv: -len(kv[1])):
            print(f"  {reason:<40} {len(ids):>2} 条  {', '.join(ids)}")

    # ---- 落盘：results/runs/<日期>/<run_id>.{json,jsonl} ----
    RUNS_DIR = RESULTS_DIR / "runs" / run_id[:10]
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    per_case = RUNS_DIR / f"{run_id}-per-case.jsonl"
    with per_case.open("w", encoding="utf-8", newline="\n") as f:
        for r in results:
            f.write(json.dumps({"run_id": run_id, **r}, ensure_ascii=False) + "\n")

    rag = get_rag_settings()
    summary = {
        "run_id": run_id,
        "dataset": dataset_fingerprint(),
        "config": {
            "top_k": TOP_K,
            "fetch_k": FETCH_K,
            "min_score": MIN_SCORE,
            "embedding_model": rag.embedding_model,
            "chunk_max_tokens": rag.max_chunk_tokens,
            "chunk_min_tokens": rag.min_chunk_tokens,
            "retrieval": "纯向量（无融合、无重排）",
            "expand_mode": args.expand_mode,
            "expand_per_hit": args.expand_per_hit,
            "expand_total": args.expand_total,
            "expand_alloc": args.expand_alloc,
            "expand_window": args.expand_window,
            "expand_select": args.expand_select,
        },
        "coverage": {
            "total": len(results),
            "positive": len(pos),
            "negative": len(neg),
            "with_anchor": len(with_anchor),
            "with_evidence": len(with_evidence),
        },
        "metrics": metrics,
        "metrics_ci95": metrics_ci95,   # Wilson 95%，小样本必看
        "anchor_audit": anchor_problems,
        "failures": failures,
    }
    summary_file = RUNS_DIR / f"{run_id}.json"
    summary_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"\n逐条: {per_case}")
    print(f"汇总: {summary_file}")


if __name__ == "__main__":
    asyncio.run(main())
