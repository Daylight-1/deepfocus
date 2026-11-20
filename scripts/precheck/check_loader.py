"""Loader 验收脚本：磁盘数对账 + 三条自检。

用法：
    cd /e/DeepFocus && .venv/Scripts/python.exe scripts/precheck/check_loader.py
    ... scripts/precheck/check_loader.py --corpus /path/to/notes
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _common import resolve_corpus

from deepfocus.services.rag import MD_SUFFIXES, SUPPORTED_SUFFIXES, load_documents


def main() -> None:
    parser = argparse.ArgumentParser(description="Loader 验收")
    parser.add_argument("--corpus", type=Path, default=None, help="语料根目录（默认读 .env 的 RAG_CORPUS_DIR）")
    corpus = resolve_corpus(parser.parse_args().corpus)

    docs = load_documents(corpus)

    disk = [p for p in corpus.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES]
    # 只有文本文件能靠 read_text 判空；pdf/pptx 是二进制
    skipped = [
        p for p in disk
        if p.suffix.lower() in MD_SUFFIXES and not p.read_text(encoding="utf-8-sig").strip()
    ]

    names = [d["source_name"] for d in docs]
    dup = sorted({n for n in names if names.count(n) > 1})
    backslash = [n for n in names if "\\" in n]
    blank = [d["source_name"] for d in docs if not d["content"].strip()]

    print(f"磁盘 md 文件   : {len(disk)}")
    print(f"入库文档数     : {len(docs)}")
    print(f"空文件（跳过） : {len(skipped)}" + (f"  -> {[p.name for p in skipped]}" if skipped else ""))
    print(f"对账           : {'OK' if len(disk) - len(skipped) == len(docs) else 'FAIL'}")
    print()
    print(f"[1] 重复 source : {dup or '无'}   {'OK' if not dup else 'FAIL'}")
    print(f"[2] 含反斜杠   : {backslash or '无'}   {'OK' if not backslash else 'FAIL'}")
    print(f"[3] 内容为空   : {blank or '无'}   {'OK' if not blank else 'FAIL'}")

    print("\n前三条 source_name：")
    for n in names[:3]:
        print(f"  {n}")
    print("\n第一条内容开头：")
    print("  " + docs[0]["content"][:60].replace("\n", " / "))


if __name__ == "__main__":
    main()
