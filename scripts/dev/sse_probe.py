"""发一条消息并收集 SSE 原始事件（排查"前端没收到某类事件"时最快）。

用法：`.venv\\Scripts\\python.exe scripts\\dev\\sse_probe.py <conversation_id> "<消息>"`
输出：`backups/sse_<id>.txt`（原始事件），终端打印 thought / delta 条数 / error 摘要。
前置：后端在 127.0.0.1:8000，`backups/.token` 里是有效登录 token。
"""

import sys
from pathlib import Path

import httpx

# ⚠️ scripts/dev/ 下要往上两级才是仓库根（挪动这个文件时记得同步改这里）
ROOT = Path(__file__).resolve().parents[2]
TOKEN = (ROOT / "backups" / ".token").read_text(encoding="ascii").strip()


def main() -> None:
    conv_id = int(sys.argv[1])
    content = sys.argv[2]
    url = f"http://127.0.0.1:8000/api/v1/conversations/{conv_id}/messages"
    out_file = ROOT / "backups" / f"sse_{conv_id}.txt"

    thoughts, errors, deltas = [], [], []
    with httpx.Client(timeout=180) as client:
        with client.stream(
            "POST", url,
            headers={"Authorization": f"Bearer {TOKEN}", "Accept": "text/event-stream"},
            json={"content": content},
        ) as resp:
            out_file.write_text("", encoding="utf-8")
            with out_file.open("a", encoding="utf-8") as fh:
                for line in resp.iter_lines():
                    fh.write(line + "\n")
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if '"type":"thought"' in payload:
                        thoughts.append(payload)
                    elif '"type":"delta"' in payload:
                        deltas.append(payload)
                    elif '"type":"error"' in payload:
                        errors.append(payload)

    print(f"SSE 原始事件已存 {out_file}")
    for t in thoughts:
        print("THOUGHT:", t[:220])
    print(f"delta 条数：{len(deltas)}")
    for e in errors:
        print("ERROR:", e[:200])


if __name__ == "__main__":
    main()