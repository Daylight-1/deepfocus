"""把标注集转成人能读的格式

.jsonl 一行一条是给脚本读的（流式、diff 干净、便于人工增删一行）；
但一条 9 个字段挤在一行里没法看，所以生成一份缩进版供阅读与 review。

以 .jsonl 为准 —— 要改标注改 jsonl，然后重跑这个脚本。
"""
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "eval" / "rag" / "datasets"
SRC = BASE / "rag-cases-v1.jsonl"
DST = BASE / "rag-cases-v1.pretty.json"


def main() -> None:
    rows = [json.loads(line) for line in SRC.read_text(encoding="utf-8").splitlines() if line.strip()]
    DST.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows)} 条 → {DST}")
    print(f"正样本 {sum(1 for r in rows if not r['irrelevant'])} / 负样本 {sum(1 for r in rows if r['irrelevant'])}")


if __name__ == "__main__":
    main()
