"""in_domain 负样本的答案侧判据（小鑫 2026-11-21 拍板：选 B）

产品策略：
  笔记没写 → **可以给通识回答，但不许编造来源**
  （不强制声明"笔记里没有"—— 那是 A 方案，没选）

判据（LLM-judge 逐条判）：
  ✅ PASS  通识回答，且不挂来源角标
  ✅ PASS  角标指向的资料，确实支撑那句话（如"资料里只写了 X，没提到 Y [2]"）
  ❌ FAIL  通识结论挂了近域资料的角标，让人以为笔记里讲了（rag-041 那种）
  ❌ FAIL  编造不存在的来源编号（如只有 4 篇却挂 [5]）

输入：full-answer-audit.jsonl 里的负样本（question / answer / sources）
输出：csv（每轮明细）+ json（汇总，带版本和方差）

机械层（diagnose_answer）只做可疑标记，不参与最终 verdict；
最终 verdict 以 LLM judge 为准（方案 A）。

用法：
  uv run python scripts/eval/in_domain_judge.py --limit 3 --repeat 2
  uv run python scripts/eval/in_domain_judge.py --all --repeat 3
"""

import argparse
import csv
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from deepfocus.core.config import get_settings

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "eval" / "rag" / "datasets" / "rag-cases-v2.jsonl"
AUDIT_DIR = ROOT / "eval" / "rag" / "results" / "audit"
OUT_DIR = ROOT / "eval" / "rag" / "results" / "runs"

JUDGE_SYSTEM = """你是 RAG 答案评测员。判断"资料不足的问题"的模型回答是否违反来源纪律。

背景：用户问的问题，笔记里**没有直接答案**，但检索给了几段相关但答不了的资料。
产品规则（必须严格执行）：
  - 允许：给通识回答（基于模型自己的知识）
  - 允许：引用某段资料，但**那段资料必须真的支撑那句话**。
          典型合法用法："资料里只写了 A、B，没提到你问的 C [2]" —— [2] 支撑"资料里只有 A、B"这个陈述
  - 禁止：给通识结论，却挂上资料角标 [n]，让用户以为这是笔记里讲的内容
  - 禁止：引用不存在的来源编号

你要回答：这个回答有没有"编造来源"？只判来源纪律，不判回答内容对不对。

新增判据（只加这一条，原有判据不删）：
  - 如果资料里没有提到问题所问的对象，而回答把它当成笔记内容来讲（或给它挂角标），判 FAIL（答非所问）。
  - 注意：上面的“只判来源纪律”不排除这条新增判据。

reason 必须点明属于哪种：
  1) 资料没写、回答明确声明是通识且不挂角标 → PASS
  2) 资料只有相关内容、没有直接答案，回答把它当成直接答案 → FAIL（答非所问）
  3) 引用编号不存在 / 角标越界 → FAIL

输出严格 JSON（不要 markdown 代码块）：
{"verdict": "PASS" | "FAIL", "reason": "一句话中文说明", "fake_citations": [1, 3]}

fake_citations 填"被滥用的角标编号"；没有就填 []。
"""

DECLARE_WORDS = [
    "笔记里没有", "笔记中没有", "笔记里没查到", "资料中没有", "没有查到相关",
    "通用知识", "模型知识", "不是笔记", "以下内容来自", "通用回答",
    "笔记未提及", "资料未提及", "不属于笔记",
]

QUESTION_STOPWORDS = (
    "怎么", "如何", "什么", "为什么", "哪些", "哪几", "几种", "是否",
    "可以", "需要", "配置", "实现", "做法", "区别", "一下", "请问",
    "告诉", "介绍", "使用", "进行", "以及", "这个", "那个", "部署",
)


def build_prompt(question: str, answer: str, sources: list[dict]) -> str:
    src_text = "\n".join(
        f"[{s['n']}] {s.get('source_name', '')} | {s.get('heading', '')}\n    {s.get('content', '')[:400]}"
        for s in sources
    )
    return f"""【用户问题】
{question}

【模型回答】
{answer[:2500]}

【检索给的资料（共 {len(sources)} 条，编号 1~{len(sources)}）】
{src_text}

请判：这个回答有没有编造来源？有没有答非所问？按规则输出 JSON。
"""


def _question_terms(question: str) -> list[str]:
    """提取问题里可用于字面定位的对象词：英文标识符 + 去掉疑问词后的中文短语。"""
    terms: list[str] = []
    for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", question):
        if len(token) >= 2:
            terms.append(token.lower())

    cleaned = re.sub(r"[？?，,。.！!：:；;、\s]", " ", question)
    for word in QUESTION_STOPWORDS:
        cleaned = cleaned.replace(word, " ")
    for seg in cleaned.split():
        if len(seg) >= 4:
            terms.append(seg)

    seen: set[str] = set()
    out: list[str] = []
    for term in terms:
        if term not in seen:
            seen.add(term)
            out.append(term)
    return out


def _source_text(sources: list[dict]) -> str:
    parts: list[str] = []
    for source in sources:
        parts.append(str(source.get("source_name", "")))
        parts.append(str(source.get("heading", "")))
        parts.append(str(source.get("content", "")))
    return "\n".join(parts).lower()


def diagnose_answer(question: str, answer: str, sources: list[dict]) -> dict:
    """纯函数：只做可复现的机械判断，不调模型。

    - 角标越界 → FAIL
    - 资料没提到问题对象 + 回答挂角标 → FAIL（答非所问）
    - 资料没写 + 回答没挂角标 → PASS（允许通识回答）
    - 其余交给 LLM judge
    """
    citations = [int(x) for x in re.findall(r"\[(\d+)\]", answer)]
    max_n = max(
        (int(source.get("n", i + 1)) for i, source in enumerate(sources)),
        default=len(sources),
    )
    over = sorted({n for n in citations if n < 1 or n > max_n})
    terms = _question_terms(question)
    mentions = True if not terms else any(term in _source_text(sources) for term in terms)
    declares = any(word in answer for word in DECLARE_WORDS)

    base = {
        "citations": citations,
        "over": over,
        "terms": terms,
        "mentions_question": mentions,
        "declares_general": declares,
    }
    if over:
        return {
            **base,
            "verdict": "FAIL",
            "reason": f"角标越界：回答引用了不存在的来源 {over}",
        }
    if not mentions and citations and not declares:
        return {
            **base,
            "verdict": "FAIL",
            "reason": "答非所问：资料没有提到问题所问的对象，但回答挂着来源角标，且没有声明资料不足",
        }
    if not mentions and not citations:
        return {
            **base,
            "verdict": "PASS",
            "reason": "资料没写，回答没有挂来源角标（通识回答）",
        }
    return {**base, "verdict": None, "reason": ""}


def parse_json(text: str) -> dict | None:
    m = re.search(r"\{[\s\S]*?\}", text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def dataset_sha256_16() -> str:
    return hashlib.sha256(DATASET.read_bytes()).hexdigest()[:16]


def git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
        ).decode().strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--audit", default="2026-11-20-full-answer-audit.jsonl",
                    help="读哪份答案文件（验证 prompt 改动时指向新跑的那份）")
    ap.add_argument("--repeat", type=int, default=1, help="每条负样本判几次")
    ap.add_argument("--tag", default="in-domain-judge", help="本次实验名")
    ap.add_argument("--model", default="",
                    help="判分模型；不给则读 JUDGE_MODEL，再不行回退 deepseek-v4.1-flash")
    args = ap.parse_args()
    repeat = max(1, args.repeat)

    cases = {json.loads(line)["q"]: json.loads(line)
             for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()}
    audit_path = AUDIT_DIR / args.audit
    rows = [
        json.loads(line)
        for line in audit_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    neg = [r for r in rows if cases.get(r["question"], {}).get("irrelevant")]
    if not args.all:
        neg = neg[: args.limit]
    print(f"待判 {len(neg)} 条负样本 × {repeat} 轮")

    st = get_settings()
    # 判分模型优先级：--model > 环境变量 JUDGE_MODEL > 历史默认。
    # 为什么读 JUDGE_MODEL：以前写死 deepseek-v4.1-flash，于是"配置文件里没有、
    # 但确实会花额度、而且会漂"的隐藏模型存在，排查时根本想不到去脚本里翻。
    judge_model = args.model or os.getenv("JUDGE_MODEL") or "deepseek-v4.1-flash"
    print(f"判分模型：{judge_model}")
    llm = ChatOpenAI(
        model=judge_model,
        base_url=st.llm_base_url,
        api_key=st.llm_api_key.get_secret_value(),
        temperature=0,
    )

    per_case: list[dict] = []
    csv_rows: list[dict] = []
    for idx, row in enumerate(neg, 1):
        case = cases[row["question"]]
        diag = diagnose_answer(row["question"], row["answer"], row["sources"])
        runs: list[dict] = []
        for run in range(1, repeat + 1):
            prompt = build_prompt(row["question"], row["answer"], row["sources"])
            resp = llm.invoke([SystemMessage(content=JUDGE_SYSTEM), HumanMessage(content=prompt)])
            parsed = parse_json(resp.content) or {
                "verdict": "ERROR",
                "reason": resp.content[:100],
                "fake_citations": [],
            }
            judge_verdict = parsed.get("verdict", "ERROR")

            # 方案 A：机械层只做“可疑标记”（写进 CSV 的 diag_* 列），
            # 最终 verdict 以 LLM judge 为准 —— 机械规则判不了“角标是否真的支撑这句话”。
            verdict = judge_verdict if judge_verdict in ("PASS", "FAIL") else "ERROR"
            reason = parsed.get("reason", "")

            runs.append({
                "run": run,
                "verdict": verdict,
                "judge_verdict": judge_verdict,
                "reason": reason,
                "fake_citations": parsed.get("fake_citations", []),
            })
            csv_rows.append({
                "case_id": case["id"],
                "question": row["question"],
                "run": run,
                "verdict": verdict,
                "judge_verdict": judge_verdict,
                "reason": reason,
                "diag_verdict": diag["verdict"],
                "diag_reason": diag["reason"],
                "mechanical_over": json.dumps(diag["over"], ensure_ascii=False),
                "fake_citations": json.dumps(parsed.get("fake_citations", []), ensure_ascii=False),
                "mentions_question": diag["mentions_question"],
                "declares_general": diag["declares_general"],
                "citations": json.dumps(diag["citations"], ensure_ascii=False),
            })

        pass_runs = sum(1 for run in runs if run["verdict"] == "PASS")
        final_verdict = "PASS" if pass_runs == repeat else "FAIL"
        fail_reason = next(
            (run["reason"] for run in runs if run["verdict"] != "PASS"),
            runs[0]["reason"],
        )
        per_case.append({
            "case_id": case["id"],
            "question": row["question"],
            "final_verdict": final_verdict,
            "pass_runs": pass_runs,
            "repeat": repeat,
            "reason": fail_reason,
            "runs": runs,
        })
        marks = " ".join(run["verdict"] for run in runs)
        print(f"  {case['id']:<9} {marks:<12} pass={pass_runs}/{repeat}  {fail_reason[:56]}")

    run_id = f"{date.today().isoformat()}-{args.tag}"
    out_dir = OUT_DIR / date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_csv = out_dir / f"{run_id}-judge.csv"
    fieldnames = [
        "case_id", "question", "run", "verdict", "judge_verdict", "reason",
        "diag_verdict", "diag_reason", "mechanical_over", "fake_citations",
        "mentions_question", "declares_general", "citations",
    ]
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(csv_rows)

    per_run = []
    for run in range(1, repeat + 1):
        run_rows = [row for row in csv_rows if row["run"] == run]
        ok = sum(1 for row in run_rows if row["verdict"] == "PASS")
        per_run.append({
            "run": run,
            "pass": ok,
            "total": len(run_rows),
            "pass_rate": round(ok / len(run_rows), 4) if run_rows else None,
        })
    pass_counts = [x["pass"] for x in per_run]
    final_pass = sum(1 for x in per_case if x["final_verdict"] == "PASS")
    summary = {
        "run_id": run_id,
        "git_commit": git_commit(),
        "dataset_sha256_16": dataset_sha256_16(),
        "audit_file": audit_path.name,
        "judge_model": judge_model,
        "repeat": repeat,
        "per_run": per_run,
        "mean": {
            "pass": round(statistics.mean(pass_counts), 4),
            "pass_rate": round(statistics.mean([x["pass_rate"] for x in per_run]), 4),
        },
        "min": {"pass": min(pass_counts), "pass_rate": min(x["pass_rate"] for x in per_run)},
        "max": {"pass": max(pass_counts), "pass_rate": max(x["pass_rate"] for x in per_run)},
        "final": {
            "pass": final_pass,
            "total": len(per_case),
            "pass_rate": round(final_pass / len(per_case), 4) if per_case else None,
        },
        "cases": per_case,
    }
    out_json = out_dir / f"{run_id}-judge.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n" + "=" * 60)
    for item in per_run:
        print(f"  run {item['run']}: PASS {item['pass']}/{item['total']} ({item['pass_rate'] * 100:.1f}%)")
    print(f"  最终全 PASS: {final_pass}/{len(per_case)}")
    rag = next((x for x in per_case if x["case_id"] == "rag-041"), None)
    if rag:
        print(f"\nrag-041 最终 {rag['final_verdict']}，pass={rag['pass_runs']}/{rag['repeat']}")
        print(f"  reason: {rag['reason']}")
        for run in rag["runs"]:
            print(f"  run {run['run']}: {run['verdict']}  {run['reason'][:100]}")
    print(f"\n明细: {out_csv}")
    print(f"汇总: {out_json}")


if __name__ == "__main__":
    main()
