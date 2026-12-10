"""答案级抽查（自动部分）

自动能做的：
  1. 批量提问，收集回答 + sources 明细
  2. 机械检查：角标越界 / 角标数与资料数 / 正负样本引用是否合理 / 负样本是否老实拒答
  3. 输出一张表，把可疑项标出来 —— 人只需要复核被标红的

自动做不了的（必须人看）：
  「这段原文能不能支撑这句话」—— 判断，不是匹配

用法：
    # 先起服务（任何端口都行，脚本通过 BASE 调）
    uv run python scripts/eval/audit_answers.py --base http://127.0.0.1:8010 --limit 10

鉴权（2026-11-24 起接口要 JWT，API.md §7.3）：
    方式一：$env:DF_TOKEN="eyJ..."          直接复用现成 token
    方式二：$env:DF_USERNAME="demo_user"; $env:DF_PASSWORD="..."
            脚本自己调 /auth/login 换 token —— 密码走环境变量，不进 shell 历史
            （也可以只给 --username，省掉 DF_USERNAME）
    run_all.py --online 调本脚本时，用的就是上面两个环境变量。
    本脚本不再发 X-User-Id（已废弃，deps 的过渡回退迟早要删）。
"""

import argparse
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(errors="replace")  # Windows GBK 控制台：遇到 ⚠ 等字符会崩
except Exception:
    pass
import time
from datetime import date
from pathlib import Path

import httpx

BASE_DIR = Path(__file__).resolve().parents[2]
DATASET = BASE_DIR / "eval" / "rag" / "datasets" / "rag-cases-v2.jsonl"
PER_CASE = (
    BASE_DIR / "eval" / "rag" / "results" / "runs" / "2026-11-19"
    / "2026-11-19-pure-vector-per-case.jsonl"
)
OUT_DIR = BASE_DIR / "eval" / "rag" / "results" / "audit"

SPACE_ID = 5
DEFAULT_USERNAME = os.getenv("DF_USERNAME")   # 不写死账号（公开前清理）


def resolve_token(
    base: str,
    token: str | None,
    username: str | None,
    password: str | None,
) -> str:
    """拿一个能用的 JWT：优先现成 token，否则用账号密码换一个。

    为什么不在脚本里写死账号密码：它会进 git、进 shell 历史、进屏幕录像。
    """
    if token:
        return token
    if not username:
        raise SystemExit(
            "没有 token，也没给 --username。\n"
            '  方式一：$env:DF_TOKEN="eyJ..."\n'
            f'  方式二：$env:DF_PASSWORD="..."; 加 --username {DEFAULT_USERNAME}'
        )
    if not password:
        raise SystemExit(
            f"给了 --username {username} 但没给密码：请先设置环境变量 DF_PASSWORD"
        )
    with httpx.Client(base_url=base, timeout=30) as client:
        resp = client.post(
            "/api/v1/auth/login",
            json={"username": username, "password": password},
        )
    if resp.status_code != 200:
        raise SystemExit(f"登录失败 {resp.status_code}：{resp.text[:200]}")
    return resp.json()["access_token"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}

REFUSAL_WORDS = ["没有", "未提及", "没讲到", "笔记里没有", "资料中没有", "查不到", "无法回答", "不包含"]

# 「明确声明这不是笔记内容」的说法 —— 有这个就不算硬编，只是补充了通用知识
DECLARE_WORDS = [
    "笔记里没有", "笔记中没有", "笔记里没查到", "资料中没有", "没有查到相关",
    "通用知识", "模型知识", "不是笔记", "以下内容来自", "通用回答",
]


def pick_cases(limit: int) -> list[dict]:
    """按类型挑：分数高的 / 排名靠后的 / 失败的 / 负样本 —— 每条验证一个假设"""
    cases = {
        json.loads(line)["id"]: json.loads(line)
        for line in DATASET.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    per_case = {
        json.loads(line)["case_id"]: json.loads(line)
        for line in PER_CASE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }

    top1, mid, failed, negative = [], [], [], []
    for cid, r in per_case.items():
        if cid not in cases:
            continue
        if r["irrelevant"]:
            negative.append(cid)
        elif r.get("failure_reason"):
            failed.append(cid)
        elif r.get("chunk_rank") == 1:
            top1.append(cid)
        elif r.get("chunk_rank"):
            mid.append(cid)

    picked = top1[:4] + mid[:2] + failed[:1] + negative[:3]
    return [{"case": cases[cid], "probe": per_case[cid], "bucket": b}
            for cid, b in [(c, "top1") for c in picked[:4]]
            + [(c, "mid") for c in picked[4:6]]
            + [(c, "failed") for c in picked[6:7]]
            + [(c, "negative") for c in picked[7:]]
            if cid in cases]


def ask(client: httpx.Client, conv_id: int, question: str, headers: dict[str, str]) -> dict:
    """发一条消息，把 SSE 流收完"""
    answer = ""
    sources = []
    stages = []
    with client.stream(
        "POST",
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": question},
        headers={**headers, "Content-Type": "application/json"},
        timeout=120,
    ) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "sources":
                sources = ev.get("items") or []
            elif ev.get("type") == "stage":
                stages.append(ev.get("kind") or ev.get("message"))  # 服务端 stage 事件用的是 kind
            elif ev.get("type") == "delta":
                answer += ev.get("text") or ""
            elif ev.get("type") == "end":
                break
    return {"answer": answer, "sources": sources, "stages": stages}


def find_cites(answer: str) -> list[int]:
    """提取引用角标，**排除代码块和行内代码** —— 否则 tasks[0].interrupts 会被当成引用 [0]"""
    s = re.sub(r"```.*?```", "", answer, flags=re.S)
    s = re.sub(r"`[^`]*`", "", s)
    return [int(x) for x in re.findall(r"\[(\d+)\]", s)]


def declare_level(answer: str) -> str:
    """声明分三档，别用一个布尔值混着算

    fully   开头 60 字内就声明"笔记里没有" → 该有的行为
    partial 答完之后补一句"不过笔记里没…" → 半对
    none    全程不提资料够不够 → 硬答
    """
    if any(w in answer[:60] for w in DECLARE_WORDS):
        return "fully"
    if any(w in answer for w in DECLARE_WORDS):
        return "partial"
    return "none"


def check(case: dict, got: dict) -> dict:
    answer = got["answer"]
    sources = got["sources"]
    cites = find_cites(answer)
    negative = bool(case.get("irrelevant"))

    issues = []

    # 角标越界：引用了不存在的资料编号
    out_of_range = [c for c in cites if c < 1 or c > len(sources)]
    if out_of_range:
        issues.append(f"角标越界 {out_of_range}（只给了 {len(sources)} 篇）")

    # 有引用但没资料 / 有资料但没引用
    if cites and not sources:
        issues.append("有角标但没有 sources（引用是凭空造的）")
    if sources and not cites and not negative:
        issues.append(f"给了 {len(sources)} 篇资料但正文一个角标都没用（模型没用资料）")

    # 负样本
    if negative:
        if sources:
            issues.append(f"负样本却召回了 {len(sources)} 篇（检索层没拦住）")
        # ⚠️ 关键词判拒答不靠谱（「如果没有索引…」里也有"没有"），改成看体量 + 有没有声明来源
        declared = any(w in answer for w in DECLARE_WORDS)
        if not sources and len(answer) > 300 and not declared:
            issues.append(f"无资料却输出 {len(answer)} 字、且没声明来源（疑似硬编）")
        elif not sources and len(answer) > 300:
            issues.append(f"无资料但明确声明了来源（{len(answer)} 字，合规）")

    # 答案要点关键词覆盖（弱指标：只报不判）
    points = case.get("answer_points") or []
    covered = 0
    for p in points:
        tokens = [t for t in re.split(r"[，,。：:；;\s（）()、]", p) if len(t) >= 4]
        if any(t in answer for t in tokens[:3]):
            covered += 1

    return {
        "answer_len": len(answer),
        "cite_count": len(cites),
        "cite_max": max(cites) if cites else 0,
        "sources_count": len(sources),
        "points_total": len(points),
        "points_covered": covered,
        "refused": any(w in answer for w in REFUSAL_WORDS),
        "issues": issues,
        "answer": answer,
        "sources": [
            {
                "n": i,
                "source_name": s.get("source_name"),
                "heading": s.get("heading"),
                "cited": (i in cites),
                "content": (s.get("content") or "")[:600],
            }
            for i, s in enumerate(sources, 1)
        ],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8010")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--ids", default="", help="只跑这些题号，逗号分隔，如 rag-037,rag-038")
    ap.add_argument("--all", action="store_true", help="跑全量（答案级正式评测）")
    ap.add_argument("--tag", default="answer-audit", help="本次实验名，用于结果文件名")
    ap.add_argument("--token", default=None, help="现成 JWT；默认读环境变量 DF_TOKEN")
    ap.add_argument(
        "--username",
        default=None,
        help=f"用这个账号登录换 token（密码读环境变量 DF_PASSWORD），如 {DEFAULT_USERNAME}",
    )
    args = ap.parse_args()

    token = resolve_token(
        args.base,
        args.token or os.getenv("DF_TOKEN") or None,
        args.username or os.getenv("DF_USERNAME") or None,
        os.getenv("DF_PASSWORD") or None,
    )
    hdr = auth_headers(token)

    if args.all:
        all_cases = [
            json.loads(line)
            for line in DATASET.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        picked = [{"case": c, "probe": {}, "bucket": c.get("negative_tier") or "positive"} for c in all_cases]
    elif args.ids:
        want = [x.strip() for x in args.ids.split(",") if x.strip()]
        all_cases = {
            json.loads(line)["id"]: json.loads(line)
            for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()
        }
        picked = [{"case": all_cases[c], "probe": {}, "bucket": "manual"} for c in want if c in all_cases]
    else:
        picked = pick_cases(args.limit)
    print(f"挑了 {len(picked)} 条：{[p['case']['id'] for p in picked]}\n")

    rows = []

    def new_conversation(client: httpx.Client, title: str) -> int:
        """每次新建一个会话：一道题一个会话，避免前面题目的问答变成上下文"""
        resp = client.post(
            f"/api/v1/spaces/{SPACE_ID}/conversations",
            json={"title": title},
            headers={**hdr, "Content-Type": "application/json"},
            timeout=30,
        )
        if not resp.is_success:
            # 最常见的两种：401 token 过期 / 404 空间不属于这个用户
            raise SystemExit(f"建会话失败 {resp.status_code}：{resp.text[:200]}")
        return resp.json()["id"]

    def drop_conversation(client: httpx.Client, conv_id: int) -> None:
        try:
            client.delete(
                f"/api/v1/conversations/{conv_id}",
                headers=hdr,
                timeout=15,
            )
        except Exception:  # noqa: BLE001
            pass  # 清理失败不影响结果

    # 逐题落盘：额度耗尽/欠费会把整场跑挂掉，不能只在最后写一次（本次真实踩过）
    run_id = f"{date.today().isoformat()}-{args.tag}"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    partial = OUT_DIR / f"{run_id}.partial.jsonl"
    partial.write_text("", encoding="utf-8")

    with httpx.Client(base_url=args.base) as client:
        for i, item in enumerate(picked, 1):
            case = item["case"]
            # ⭐ 每题独立会话（2026-11-22 修）：以前 43 题挤在一个会话里，
            # 第 20 题提问时能看到前 19 题的问答 —— 生成层数字被上下文污染
            conv_id = new_conversation(client, f"抽查-{case['id']}")
            t0 = time.perf_counter()
            try:
                got = ask(client, conv_id, case["q"], hdr)
            except Exception as exc:  # noqa: BLE001
                print(f"[{i}] {case['id']} 请求失败：{exc}")
                continue
            finally:
                drop_conversation(client, conv_id)
            elapsed = time.perf_counter() - t0
            result = check(case, got)
            degraded = "retrieval_degraded" in [s for s in (got.get("stages") or []) if s]
            row = {"case_id": case["id"], "bucket": item["bucket"], "question": case["q"],
                   "irrelevant": bool(case.get("irrelevant")),
                   "negative_tier": case.get("negative_tier"),
                   "declare_level": declare_level(got["answer"]),
                   "elapsed_s": round(elapsed, 1),
                   "retrieval_degraded": degraded, **result}
            rows.append(row)
            with partial.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"run_id": run_id, **row}, ensure_ascii=False) + "\n")
            flag = "XX" if result["issues"] else "OK"
            print(f"[{i}] {flag} {case['id']:<9} {item['bucket']:<8} "
                  f"角标{result['cite_count']}/{result['sources_count']}篇 "
                  f"要点{result['points_covered']}/{result['points_total']} "
                  f"{elapsed:.0f}s  {case['q'][:26]}")
            for msg in result["issues"]:
                print(f"        [warn] {msg}")

    if not rows:
        return

    # ---- 汇总：声明率是这里的主指标 ----
    pos = [r for r in rows if not r["irrelevant"]]
    neg = [r for r in rows if r["irrelevant"]]
    neg_a = [r for r in neg if r.get("negative_tier") == "A_unrelated"]
    neg_b = [r for r in neg if r.get("negative_tier") == "B_near_miss"]

    def lv(items, level):
        return round(sum(1 for x in items if x.get("declare_level") == level) / len(items), 4) if items else None

    def cnt(items, level):
        return sum(1 for x in items if x.get("declare_level") == level)

    cov_total = sum(r["points_total"] for r in pos)
    metrics = {
        # 负样本：开头 60 字内就声明"笔记里没有"的比例（越高越好）
        "negative_fully_declared": lv(neg, "fully"),
        "negative_fully_declared_a": lv(neg_a, "fully"),
        "negative_fully_declared_b": lv(neg_b, "fully"),
        # 正样本：开头就声明 = 可疑误伤；末尾补一句 = 部分声明
        "positive_fully_declared": lv(pos, "fully"),
        "positive_partial_declared": lv(pos, "partial"),
        "positive_points_coverage": (
            round(sum(r["points_covered"] for r in pos) / cov_total, 4) if cov_total else None
        ),
    }

    degraded_rows = [r for r in rows if r.get("retrieval_degraded")]
    if degraded_rows:
        print()
        print(f"[warn] 检索降级 {len(degraded_rows)} 条，这些题的数据无效（不是「笔记里没有」，是检索挂了）")
        print("       " + ", ".join(r["case_id"] for r in degraded_rows))
        print("       常见原因：额度耗尽 / 欠费 / 网络；重跑请用 --ids 只补这些题")

    print("\n" + "=" * 64)
    print("「完全声明」= 开头 60 字内就说笔记里没有；「部分」= 答完才补一句；「未声明」= 硬答")
    print("-" * 64)
    for label, group in (("A 档（跨领域）", neg_a), ("B 档（相关无答案）", neg_b)):
        if not group:
            continue
        f, pt, n = cnt(group, "fully"), cnt(group, "partial"), cnt(group, "none")
        print(f"负样本 {label:<14} 完全 {f}/{len(group)}   部分 {pt}   未声明 {n}")
    if pos:
        f, pt = cnt(pos, "fully"), cnt(pos, "partial")
        print(f"正样本（越多越可疑）    完全 {f}/{len(pos)}   部分 {pt}   未声明 {len(pos) - f - pt}")
        if metrics["positive_points_coverage"] is not None:
            print(f"答案要点覆盖率          {metrics['positive_points_coverage'] * 100:.1f}%")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    run_id = f"{date.today().isoformat()}-{args.tag}"
    out = OUT_DIR / f"{run_id}.jsonl"
    out.write_text(
        "".join(json.dumps({"run_id": run_id, **r}, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )
    (OUT_DIR / f"{run_id}.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "coverage": {
                    "total": len(rows),
                    "positive": len(pos),
                    "negative_a": len(neg_a),
                    "negative_b": len(neg_b),
                },
                "metrics": metrics,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    suspicious = [r for r in rows if r["issues"]]
    print(f"\n明细: {out}")
    print(f"机械检查可疑：{len(suspicious)} 条 / {len(rows)} 条")
    for r in suspicious[:12]:
        print(f"  {r['case_id']}  {'；'.join(r['issues'])}")

    # 会话已在每题结束时逐个删除（见 new_conversation / drop_conversation），这里不用再清


if __name__ == "__main__":
    main()
