"""录制一条完整链路：技能 → 计划 → 确认卡 → 写入 → 验收。
用法：python scripts/dev/record_demo.py [space_id]
输出：终端打印事件序列（供 docs/DEMO.md 引用）+ 落库结论。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8000/api/v1"
TOKEN = (ROOT / "backups" / ".token").read_text(encoding="ascii").strip()
H = {"Authorization": f"Bearer {TOKEN}"}


def stream(client: httpx.Client, url: str, payload: dict) -> tuple[list[dict], dict | None]:
    events: list[dict] = []
    approval = None
    with client.stream("POST", url, headers={**H, "Accept": "text/event-stream"}, json=payload) as resp:
        for line in resp.iter_lines():
            if not line.startswith("data:"):
                continue
            body = line[5:].strip()
            try:
                ev = json.loads(body)
            except json.JSONDecodeError:
                continue
            kind = ev.get("type")
            events.append(ev)
            if kind == "pending_approval":
                approval = ev
            if kind == "end":
                break
    return events, approval


def summarize(events: list[dict]) -> None:
    for i, ev in enumerate(events, 1):
        kind = ev.get("type")
        if kind == "delta":
            continue
        detail = ""
        if kind == "skill":
            detail = ev.get("name")
        elif kind == "thought":
            detail = f"step={ev.get('step')} {(ev.get('text') or '')[:70]}"
        elif kind == "task":
            steps = ev.get("steps") or []
            detail = f"{len(steps)} 步"
        elif kind == "sources":
            detail = f"{len(ev.get('items') or [])} 条引用"
        elif kind == "pending_approval":
            detail = f"action={ev.get('action')} thread={str(ev.get('thread_id'))[:8]}"
        elif kind == "error":
            detail = f"{ev.get('code')} {ev.get('message')}"
        print(f"  {i:02d} {kind:16} {detail}")
    deltas = [e for e in events if e.get("type") == "delta"]
    print(f"  .. delta x{len(deltas)}，正文 {sum(len(e.get('text') or '') for e in deltas)} 字")


def main() -> None:
    space_id = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    # 第二个参数决定确认卡上点哪个：approve（默认）/ reject / edit
    decision = sys.argv[2] if len(sys.argv) > 2 else "approve"
    with httpx.Client(timeout=240) as client:
        conv = client.post(f"{BASE}/spaces/{space_id}/conversations", headers=H, json={"title": "演示：排计划"}).json()
        cid = conv["id"]
        print(f"会话 id = {cid}\n")

        print("① 发一条带技能的消息：/study-plan 帮我排这周的学习计划")
        t0 = time.time()
        events, approval = stream(
            client,
            f"{BASE}/conversations/{cid}/messages",
            {"content": "/study-plan 帮我排这周的学习计划，重点是 B+ 树和 LangGraph，每天别超过 90 分钟"},
        )
        print(f"   耗时 {time.time() - t0:.1f}s")
        summarize(events)

        if not approval:
            print("\n[!] 没有出现确认卡，链路在这里就结束了")
            return

        draft = approval.get("draft") or {}
        print(f"\n② 确认卡内容：action={approval.get('action')}，draft 键={list(draft)}")
        for k in ("days", "week_start", "summary"):
            if k in draft:
                print(f"   {k} = {str(draft[k])[:120]}")

        print(f"\n③ 用户点「{decision}」（resume）")
        t1 = time.time()
        events2, approval2 = stream(
            client,
            f"{BASE}/conversations/{cid}/resume",
            {"decision": decision, "message": "这版太满了，减到每天 60 分钟以内" if decision != "approve" else ""},
        )
        print(f"   耗时 {time.time() - t1:.1f}s")
        summarize(events2)

        print("\n④ 落库校验：查这个空间的计划")
        plans = client.get(f"{BASE}/spaces/{space_id}/plans", headers=H).json()
        items = plans if isinstance(plans, list) else plans.get("plans") or plans.get("items") or []
        print(f"   计划数 = {len(items)}")
        if items:
            p = items[0]
            days = p.get("days") or []
            total = sum(int(i.get("minutes") or 0) for d in days for i in (d.get("items") or []))
            print(f"   最新一份：id={p.get('id')} week_start={p.get('week_start')} days={len(days)} 总分钟={total}")


if __name__ == "__main__":
    main()