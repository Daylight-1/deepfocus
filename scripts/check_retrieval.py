"""检索验收：5 问基线。

为什么要单独一关：代码跑通不等于召回的准。而且模型本来就会答通用技术问题，
"它答对了"证明不了 RAG 生效——所以掺了两个只有语料里才有答案的问题。

top-1 命中率就是这个项目的检索基线，后面改切分参数 / 加混合检索 / 加重排，
都拿它当对照。

用法：cd /e/DeepFocus && .venv/Scripts/python.exe scripts/check_retrieval.py
"""

import asyncio

from deepfocus.core.db import SessionLocal
from deepfocus.services.rag.retrieval import search

# (问题, 期望命中的文档关键词；空串 = 无法预期，只看结果)
CASES = [
    ("checkpoint 和 df_message 有什么区别", "14_持久化"),
    ("我的 checkpoint 笔记里记了几个实操坑", "14_持久化"),
    ("Agent 中间件能做什么", "中间件"),
    ("切分为什么要按 token 不按字符", "TextLoader"),
    ("我给 RAG 语料挑了多少篇笔记", ""),
    # 下面两个是故意无关的：看分数下限，决定 min_score 能不能设
    ("今天郑州天气怎么样", ""),
    ("红烧肉怎么做", ""),
]


async def main() -> None:
    total = sum(1 for _, expect in CASES if expect)
    hit = 0

    async with SessionLocal() as db:
        for index, (question, expect) in enumerate(CASES, 1):
            chunks = await search(db, 1, question, top_k=4)

            print(f"\n[{index}] {question}")
            if expect:
                print(f"    期望：{expect}")
            if not chunks:
                print("    ⚠️ 没召回任何内容")
                continue

            for rank, chunk in enumerate(chunks, 1):
                name = chunk["source_name"].split("/")[-1]
                heading = (chunk["heading"] or "")[:32]
                print(f"    {rank}. {chunk['score']:.4f}  {name[:38]:<38} | {heading}")

            if expect:
                ok = expect in chunks[0]["source_name"]
                hit += ok
                print(f"    top-1 {'✅ 命中' if ok else '❌ 未命中'}")

    print(f"\n=== top-1 命中 {hit}/{total} ===")


if __name__ == "__main__":
    asyncio.run(main())
