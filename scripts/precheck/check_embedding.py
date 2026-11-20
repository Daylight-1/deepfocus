"""Embedding 验收：批处理、维度、顺序对应。

顺序这关必须验：入库时 chunk 列表和向量列表是两个并列数组，
只要错一位，"这段内容"和"它的向量"就永久错配，而且不报错。

用法：cd /e/DeepFocus && .venv/Scripts/python.exe scripts/precheck/check_embedding.py
"""

import asyncio
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _common import resolve_corpus

from deepfocus.core.contracts import DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS
from deepfocus.core.config import get_rag_settings
from deepfocus.services.rag import (
    EMBED_API_MAX_BATCH_SIZE,
    count_tokens,
    embed_texts,
    get_embed_client,
    load_documents,
    split_document,
)


def cos(a: list[float], b: list[float]) -> float:
    va, vb = np.array(a), np.array(b)
    return float(va @ vb / (np.linalg.norm(va) * np.linalg.norm(vb)))


async def main() -> None:
    corpus = resolve_corpus(None)
    rag_settings = get_rag_settings()
    docs = load_documents(corpus)

    chunks: list[dict] = []
    for d in docs[:6]:
        chunks.extend(
            split_document(d["content"], d["source_name"], settings=rag_settings)
        )
    texts = [
        c["content"] for c in chunks[: EMBED_API_MAX_BATCH_SIZE * 2 + 5]
    ]  # 跨 3 个批次

    vectors, tokens = await embed_texts(texts)

    print(f"输入 {len(texts)} 条 -> 返回 {len(vectors)} 条向量")
    print(
        f"维度        : {len(vectors[0])}  "
        f"{'OK' if len(vectors[0]) == DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS else 'FAIL'}"
        f"（期望 {DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS}）"
    )
    print(f"数量一致    : {'OK' if len(vectors) == len(texts) else 'FAIL'}")
    print(f"token 用量  : {tokens}（cl100k 估 {sum(count_tokens(t) for t in texts)}）")

    # 顺序校验：把首末两条单独再嵌一次，对比能否对应回原位置
    v_first, v_last = vectors[0], vectors[-1]
    pair, _ = await embed_texts([texts[-1], texts[0]])
    same_last = cos(v_last, pair[0])
    same_first = cos(v_first, pair[1])
    wrong = cos(v_first, pair[0])

    print("\n顺序校验（余弦相似度，1.0 = 完全相同方向）：")
    print(f"  末条 -> 单独重嵌的第 1 条 : {same_last:.4f}")
    print(f"  首条 -> 单独重嵌的第 2 条 : {same_first:.4f}")
    print(f"  首条 -> 单独重嵌的第 1 条 : {wrong:.4f}  （应该明显更低）")
    ok = same_last > 0.999 and same_first > 0.999 and wrong < 0.95
    print(f"  判定: {'OK 顺序一一对应' if ok else 'FAIL 顺序可能错位'}")

    # 直连 API，绕过 embed_texts 内部分批，才测得出真正的上限
    print("\n批量上限实测（直连，绕过内部分批）: ", end="")
    client = get_embed_client()
    try:
        await client.embeddings.create(
            model=rag_settings.embedding_model,
            input=["x"] * (EMBED_API_MAX_BATCH_SIZE + 1),
        )
        print(
            f"{EMBED_API_MAX_BATCH_SIZE + 1} 条也能过，"
            f"说明真实上限比 {EMBED_API_MAX_BATCH_SIZE} 大"
        )
    except Exception as e:
        print(f"{EMBED_API_MAX_BATCH_SIZE + 1} 条被拒 -> {str(e)[-90:]}")


if __name__ == "__main__":
    asyncio.run(main())
