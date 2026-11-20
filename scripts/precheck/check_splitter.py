"""Splitter 验收脚本：全量切一遍，看 token 分布和抽样。

用法：
    cd /e/DeepFocus && .venv/Scripts/python.exe scripts/precheck/check_splitter.py
    ... scripts/precheck/check_splitter.py --corpus /path/to/notes
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _common import resolve_corpus

from deepfocus.services.rag import (
    SLIDE_SUFFIXES,
    count_tokens,
    load_documents,
    split_document,
)
from deepfocus.core.config import get_rag_settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Splitter 验收")
    parser.add_argument("--corpus", type=Path, default=None, help="语料根目录（默认读 .env 的 RAG_CORPUS_DIR）")
    corpus = resolve_corpus(parser.parse_args().corpus)
    rag_settings = get_rag_settings()

    docs = load_documents(corpus)

    all_chunks: list[dict] = []
    per_doc: list[tuple[str, int]] = []
    for d in docs:
        suffix = Path(d["source_name"]).suffix.lower()
        # 阈值跟着 split_document 走：PPT 一页一个知识点，本来就允许短
        min_t = (
            rag_settings.slide_min_chunk_tokens
            if suffix in SLIDE_SUFFIXES
            else rag_settings.min_chunk_tokens
        )
        chunks = split_document(d["content"], d["source_name"], settings=rag_settings)
        for c in chunks:
            c["_tokens"] = count_tokens(c["content"])
            c["_min_t"] = min_t
        all_chunks.extend(chunks)
        per_doc.append((d["source_name"], len(chunks)))

    toks = sorted(c["_tokens"] for c in all_chunks)
    n = len(toks)

    print(f"文档数     : {len(docs)}")
    print(f"chunk 总数 : {n}")
    print(f"平均每篇   : {n / len(docs):.1f}")
    print()
    print(f"token min  : {toks[0]}")
    print(f"token p50  : {toks[n // 2]}")
    print(f"token p90  : {toks[int(n * 0.9)]}")
    print(f"token max  : {toks[-1]}")
    print()
    over = [
        c for c in all_chunks
        if c["_tokens"] > rag_settings.max_chunk_tokens * 1.15
    ]
    short = [c for c in all_chunks if c["_tokens"] < c["_min_t"]]
    no_head = [c for c in all_chunks if not c["heading"]]
    print(f"超 {rag_settings.max_chunk_tokens} token 超 15% : {len(over)}   {'OK' if not over else 'CHECK'}")
    print("  （允许 15% 余量：碎片并回前一片时会略超，宁可超一点也不留断句碎片）")
    print(
        "短于对应文件类型阈值 "
        f"(普通文档 {rag_settings.min_chunk_tokens}, PPT 1): "
        f"{len(short)}   {'OK' if not short else 'CHECK'}"
    )
    print(f"无 heading（首个标题前的正文）：{len(no_head)}")
    print()

    print("=== 产出最多的 5 篇 ===")
    for name, cnt in sorted(per_doc, key=lambda x: -x[1])[:5]:
        print(f"  {cnt:>4}  {name}")
    print("\n=== 抽样：03_State 那篇的前 3 条 ===")
    sample = next(d for d in docs if "03_State" in d["source_name"])
    for c in split_document(
        sample["content"], sample["source_name"], settings=rag_settings
    )[:3]:
        print(f"\n  heading: {c['heading']}")
        print(f"  tokens={count_tokens(c['content'])}  " + c["content"][:80].replace("\n", " / "))


if __name__ == "__main__":
    main()
