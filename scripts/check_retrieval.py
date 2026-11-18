"""检索验收：读标注集，算 Recall@k。

标注集在 scripts/rag_eval_cases.jsonl，一行一个 JSON：

    {"q": "问题", "expect": ["文件名关键词", ...]}

- expect 非空 → 正样本：前 k 条里任意一条的文件名包含任一关键词就算命中
- expect 为空 → 负样本：期望召回 0 条，用来验证阈值有没有把无关问题挡住

为什么 @k 而不是 top-1：模型拿到的是 k 条上下文，答案排第 2 和第 1 一样能答对，
真正致命的是"压根没召回"。所以主指标是 Recall@k，top-1 只作参考。

用法：
    cd /e/DeepFocus && .venv/Scripts/python.exe scripts/check_retrieval.py
    cd /e/DeepFocus && .venv/Scripts/python.exe scripts/check_retrieval.py -v   # 打印每条 top-k
"""

import asyncio
import json
import sys
from pathlib import Path

from deepfocus.core.db import SessionLocal
from deepfocus.services.rag.retrieval import search

CASES_FILE = Path(__file__).with_name("rag_eval_cases.jsonl")
TOP_K = 4
VERBOSE = "-v" in sys.argv
USER_ID = 1


def load_cases() -> list[dict]:
    cases = []
    for lineno, line in enumerate(CASES_FILE.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            cases.append(json.loads(line))
        except json.JSONDecodeError as err:
            raise SystemExit(f"第 {lineno} 行不是合法 JSON：{err}") from err
    return cases


async def main() -> None:
    cases = load_cases()
    positive = [c for c in cases if c.get("expect")]
    negative = [c for c in cases if not c.get("expect")]

    hit = 0
    top1_hit = 0
    filtered = 0
    failures: list[str] = []

    async with SessionLocal() as db:
        for index, case in enumerate(cases, 1):
            question = case["q"]
            expect = case.get("expect") or []
            chunks = await search(db, USER_ID, question, top_k=TOP_K)
            names = [c["source_name"] for c in chunks]

            if expect:
                # 第一条命中的位置（从 1 起），None 表示前 k 条都没有
                rank = next(
                    (r for r, name in enumerate(names, 1) if any(e in name for e in expect)),
                    None,
                )
                if rank is not None:
                    hit += 1
                    if rank == 1:
                        top1_hit += 1
                    mark = f"✅ 第{rank}条"
                else:
                    mark = "❌ 未进前4"
                    failures.append(
                        f"{question}  →  期望 {expect}，实际 "
                        f"{[n.split('/')[-1] for n in names[:2]]}"
                    )
                top = f"{chunks[0]['score']:.4f}" if chunks else "  --  "
                print(f"[{index:>2}] {mark}  {top}  {question}")
            else:
                ok = len(chunks) == 0
                filtered += ok
                mark = "✅ 已过滤" if ok else f"❌ 漏进 {len(chunks)} 条"
                print(f"[{index:>2}] {mark}  {len(chunks)} 条  {question}")
                if not ok:
                    failures.append(
                        f"{question}  →  负样本却召回：{[n.split('/')[-1] for n in names]}"
                    )

            if VERBOSE and chunks:
                for r, c in enumerate(chunks, 1):
                    print(
                        f"        {r}. {c['score']:.4f}  "
                        f"{c['source_name'].split('/')[-1][:34]:<34} | "
                        f"{(c['heading'] or '')[:28]}"
                    )

    print("\n" + "=" * 60)
    if positive:
        print(
            f"正样本  Recall@{TOP_K} = {hit}/{len(positive)}"
            f"  ({hit / len(positive) * 100:.1f}%)"
        )
        print(f"        top-1 命中   = {top1_hit}/{len(positive)}")
    if negative:
        print(f"负样本  正确过滤   = {filtered}/{len(negative)}")
    if failures:
        print(f"\n未通过 {len(failures)} 条：")
        for line in failures:
            print(f"  - {line}")
    else:
        print("\n全部通过")


if __name__ == "__main__":
    asyncio.run(main())
