"""检索评测：文档级 + chunk 级 Recall@k + MRR@k

数据：eval/rag/datasets/rag-cases-v1.jsonl（一行一题）
输出：eval/rag/results/<日期>-<tag>-per-case.jsonl + <日期>-<tag>.json

三种判定，从粗到细：
  文档级  前 k 条里有没有来自「对的那篇文档」的       ← 老口径，会把同文档的错误段落算成命中
  chunk级 前 k 条里有没有包含「锚点」的那一段          ← 真口径，只有标了锚点的题才参与
  MRR     答案段排第几名，第 1 名得 1 分、第 2 名 0.5  ← 衡量"排得够不够靠前"

为什么要多取 FETCH_K=20 条：只取前 4 条的话，分不清「压根没召回」和「召回了但排在 5~20 名」，
而这两种的改法完全不同（前者调阈值/改写，后者调排序）。

用法：
    uv run python scripts/check_retrieval.py
    uv run python scripts/check_retrieval.py -v            # 打印每题召回明细
    uv run python scripts/check_retrieval.py --tag pure-vector   # 标记本次实验名
"""

import argparse
import asyncio
import json
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import text

from deepfocus.core.config import get_rag_settings
from deepfocus.core.db import SessionLocal
from deepfocus.services.rag.retrieval import search

BASE = Path(__file__).resolve().parent.parent
DATASET = BASE / "eval" / "rag" / "datasets" / "rag-cases-v1.jsonl"
RESULTS_DIR = BASE / "eval" / "rag" / "results"

TOP_K = 4
FETCH_K = 20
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


async def evaluate_case(db, case: dict, verbose: bool) -> dict:
    q = case["q"]
    expect = case.get("expect") or []
    anchor = (case.get("expected_chunks") or [{}])[0].get("anchor") if case.get("expected_chunks") else None

    # 多取一些，好区分「没召回」和「排在后面」
    chunks = await search(db, USER_ID, q, top_k=FETCH_K, min_score=MIN_SCORE)

    def doc_rank_of(name: str) -> int | None:
        if not expect:
            return None
        return next((r for r, n in enumerate([c["source_name"] for c in chunks], 1) if any(e in n for e in expect)), None)

    def anchor_rank_of(pos: int) -> int | None:
        if not anchor:
            return None
        return next((r for r, c in enumerate(chunks[:pos], 1) if anchor in c["content"]), None)

    doc_rank = doc_rank_of("")
    chunk_rank_k = anchor_rank_of(TOP_K)
    chunk_rank_all = anchor_rank_of(FETCH_K)

    result = {
        "case_id": case.get("id"),
        "question": q,
        "query_type": case.get("query_type"),
        "difficulty": case.get("difficulty"),
        "irrelevant": bool(case.get("irrelevant")),
        "negative_tier": case.get("negative_tier"),
        "has_anchor": bool(anchor),
        "anchor": anchor,
        "retrieved": [
            {
                "rank": r,
                "chunk_id": c["chunk_id"],
                "source_name": c["source_name"],
                "heading": c["heading"],
                "score": round(c["score"], 4),
                "matched_doc": bool(expect) and any(e in c["source_name"] for e in expect),
                "matched_anchor": bool(anchor) and anchor in c["content"],
            }
            for r, c in enumerate(chunks[:TOP_K], 1)
        ],
        "doc_rank": doc_rank,
        "chunk_rank": chunk_rank_all,
        "failure_reason": None,
    }

    # ---- 负样本：期望一条都不召回 ----
    if case.get("irrelevant"):
        result["doc_recall_at_k"] = None
        result["chunk_recall_at_k"] = None
        result["rr"] = None
        if chunks:
            result["failure_reason"] = "all_irrelevant"
        return result

    # ---- 正样本 ----
    doc_hit = doc_rank is not None and doc_rank <= TOP_K
    result["doc_recall_at_k"] = 1 if doc_hit else 0

    if anchor:
        hit = chunk_rank_k is not None
        result["chunk_recall_at_k"] = 1 if hit else 0
        result["rr"] = round(1.0 / chunk_rank_k, 4) if hit else 0.0
        if not hit:
            n_in_corpus = await count_anchor_in_corpus(db, anchor)
            if n_in_corpus == 0:
                result["failure_reason"] = "anchor_not_in_corpus"
            elif chunk_rank_all is not None:
                result["failure_reason"] = "ranked_below_k"
            elif doc_hit:
                result["failure_reason"] = "doc_recalled_anchor_missed"
            else:
                result["failure_reason"] = "no_recall"
    else:
        # 没标锚点，只能做文档级
        result["chunk_recall_at_k"] = None
        result["rr"] = None
        if not doc_hit:
            # 有召回但都不是对的那篇 → 文档级失败；一条都没有 → 压根没召回
            result["failure_reason"] = "doc_not_in_topk" if chunks else "no_recall"
        result["anchor"] = None

    if verbose:
        flag = "OK " if (result["chunk_recall_at_k"] == 1 or (anchor is None and doc_hit)) else "XX "
        print(f"[{result['case_id']}] {flag} doc#{doc_rank} chunk#{chunk_rank_all}  {q}")
        for c in result["retrieved"]:
            mark = "*" if c["matched_anchor"] else ("~" if c["matched_doc"] else " ")
            print(
                f"      {c['rank']}. {c['score']:.4f} {mark} "
                f"{c['source_name'].split('/')[-1][:32]:<32} | {(c['heading'] or '')[:30]}"
            )
    return result


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--tag", default="pure-vector", help="本次实验名，用于结果文件名")
    args = parser.parse_args()

    cases = load_cases()
    run_id = f"{date.today().isoformat()}-{args.tag}"

    results: list[dict] = []
    async with SessionLocal() as db:
        for case in cases:
            results.append(await evaluate_case(db, case, args.verbose))

    pos = [r for r in results if not r["irrelevant"]]
    neg = [r for r in results if r["irrelevant"]]
    with_anchor = [r for r in pos if r["has_anchor"]]

    doc_hits = sum(1 for r in pos if r["doc_recall_at_k"] == 1)
    doc_top1 = sum(1 for r in pos if r["doc_rank"] == 1)
    chunk_hits = sum(1 for r in with_anchor if r["chunk_recall_at_k"] == 1)
    chunk_top1 = sum(1 for r in with_anchor if r["chunk_rank"] == 1)
    mrr = (sum(r["rr"] for r in with_anchor) / len(with_anchor)) if with_anchor else 0.0
    filtered = sum(1 for r in neg if r["failure_reason"] is None)
    neg_a = [r for r in neg if r["negative_tier"] == "A_unrelated"]
    neg_b = [r for r in neg if r["negative_tier"] == "B_near_miss"]
    filt_a = sum(1 for r in neg_a if r["failure_reason"] is None)
    filt_b = sum(1 for r in neg_b if r["failure_reason"] is None)

    metrics = {
        "document_recall_at_k": round(doc_hits / len(pos), 4) if pos else None,
        "document_top1_rate": round(doc_top1 / len(pos), 4) if pos else None,
        "chunk_recall_at_k": round(chunk_hits / len(with_anchor), 4) if with_anchor else None,
        "chunk_top1_rate": round(chunk_top1 / len(with_anchor), 4) if with_anchor else None,
        "mrr_at_k": round(mrr, 4) if with_anchor else None,
        "negative_filter_rate": round(filtered / len(neg), 4) if neg else None,
        "negative_filter_rate_unrelated": round(filt_a / len(neg_a), 4) if neg_a else None,
        "negative_filter_rate_near_miss": round(filt_b / len(neg_b), 4) if neg_b else None,
    }

    failures = [
        {"case_id": r["case_id"], "question": r["question"], "reason": r["failure_reason"]}
        for r in results
        if r["failure_reason"]
    ]

    # ---- 终端汇报 ----
    print("\n" + "=" * 62)
    print(f"run: {run_id}")
    print(f"数据: {DATASET.name}   配置: top_k={TOP_K} (取 {FETCH_K} 条判断排名) min_score={MIN_SCORE}")
    print("-" * 62)
    if pos:
        print(f"文档级 Recall@{TOP_K}  = {doc_hits}/{len(pos)}  ({metrics['document_recall_at_k'] * 100:.1f}%)   ← 老口径")
        print(f"文档级 Top-1          = {doc_top1}/{len(pos)}  ({metrics['document_top1_rate'] * 100:.1f}%)   ← 第一段就来自对的文档")
    if with_anchor:
        print(
            f"chunk 级 Recall@{TOP_K} = {chunk_hits}/{len(with_anchor)}  "
            f"({metrics['chunk_recall_at_k'] * 100:.1f}%)   ← 真口径（只算 {len(with_anchor)} 条有锚点的）"
        )
        print(f"chunk 级 Top-1        = {chunk_top1}/{len(with_anchor)}  ({metrics['chunk_top1_rate'] * 100:.1f}%)   ← 第一段就是答案")
        print(f"MRR@{TOP_K}           = {metrics['mrr_at_k']:.4f}")
    else:
        print("chunk 级：没有题标锚点，跳过")
    if neg_a:
        print(f"负样本 A 档（跨领域）  = {filt_a}/{len(neg_a)}  ({metrics['negative_filter_rate_unrelated'] * 100:.1f}%)")
    if neg_b:
        print(f"负样本 B 档（相关无答案）= {filt_b}/{len(neg_b)}  ({metrics['negative_filter_rate_near_miss'] * 100:.1f}%)   ← 真实拒答能力")
    print(f"未标锚点（只做文档级） = {len(pos) - len(with_anchor)} 条")

    if failures:
        print(f"\n未通过 {len(failures)} 条：")
        by_reason: dict[str, list[str]] = {}
        for f in failures:
            by_reason.setdefault(f["reason"], []).append(f["case_id"])
        for reason, ids in sorted(by_reason.items(), key=lambda kv: -len(kv[1])):
            print(f"  {reason:<26} {len(ids):>2} 条  {', '.join(ids)}")

    # ---- 落盘 ----
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    per_case = RESULTS_DIR / f"{run_id}-per-case.jsonl"
    with per_case.open("w", encoding="utf-8", newline="\n") as f:
        for r in results:
            f.write(json.dumps({"run_id": run_id, **r}, ensure_ascii=False) + "\n")

    rag = get_rag_settings()
    summary = {
        "run_id": run_id,
        "dataset": DATASET.name,
        "config": {
            "top_k": TOP_K,
            "fetch_k": FETCH_K,
            "min_score": MIN_SCORE,
            "embedding_model": rag.embedding_model,
            "chunk_max_tokens": rag.max_chunk_tokens,
            "chunk_min_tokens": rag.min_chunk_tokens,
            "retrieval": "纯向量（无融合、无重排）",
        },
        "coverage": {
            "total": len(results),
            "positive": len(pos),
            "negative": len(neg),
            "with_anchor": len(with_anchor),
        },
        "metrics": metrics,
        "failures": failures,
    }
    summary_file = RESULTS_DIR / f"{run_id}.json"
    summary_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"\n逐条: {per_case}")
    print(f"汇总: {summary_file}")


if __name__ == "__main__":
    asyncio.run(main())
