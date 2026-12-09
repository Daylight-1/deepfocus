"""改 `.env` 里的一个键（不进 git）。

为什么用脚本：.env 里有中文注释，PowerShell 的 Set-Content/Add-Content 会把编码写坏
（PITFALLS：PS 5.1 的 -Encoding utf8 会加 BOM，ANSI 会毁中文）。

用法：`.venv\\Scripts\\python.exe scripts\\dev\\set_env.py AGENT_MULTI_AGENT_ENABLED true`
"""

import sys
from pathlib import Path

# ⚠️ scripts/dev/ 下要往上两级才是仓库根（挪动这个文件时记得同步改这里）
ROOT = Path(__file__).resolve().parents[2]
ENV = ROOT / ".env"


def upsert(key: str, value: str) -> None:
    lines = ENV.read_text(encoding="utf-8").splitlines()
    out, replaced = [], False
    for line in lines:
        if line.strip().startswith(f"{key}="):
            out.append(f"{key}={value}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"{key}={value}")
    ENV.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{key}={value} ({'updated' if replaced else 'appended'})")


if __name__ == "__main__":
    upsert(sys.argv[1], sys.argv[2])