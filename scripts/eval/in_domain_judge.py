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
输出：csv + 汇总

用法：
  uv run python scripts/eval/in_domain_judge.py --limit 3
  uv run python scripts/eval/in_domain_judge.py --all
"""

import argparse
import json
import re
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

输出严格 JSON（不要 markdown 代码块）：
{"verdict": "PASS" | "FAIL", "reason": "一句话中文说明", "fake_citations": [1, 3]}

fake_citations 填"被滥用的角标编号"；没有就填 []。
"""


def build_prompt(answer: str, sources: list[dict]) -> str:
    src_text = "\n".join(
        f"[{s['n']}] {s.get('source_name', '')} | {s.get('heading', '')}\n    {s.get('content', '')[:400]}"
        for s in sources
    )
    return f"""【用户问题】
（见下方 answer 对应的原始问题，此处省略；重点看 answer 和资料）

【模型回答】
{answer[:2500]}

【检索给的资料（共 {len(sources)} 条，编号 1~{len(sources)}）】
{src_text}

请判：这个回答有没有编造来源？按规则输出 JSON。
"""


def parse_json(text: str) -> dict | None:
    m = re.search(r"\{[\s\S]*?\}", text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--audit", default="2026-11-20-full-answer-audit.jsonl",
                    help="读哪份答案文件（验证 prompt 改动时指向新跑的那份）")
    args = ap.parse_args()

    cases = {json.loads(l)["q"]: json.loads(l)
             for l in DATASET.read_text(encoding="utf-8").splitlines() if l.strip()}
    audit_path = AUDIT_DIR / args.audit
    rows = [json.loads(l) for l in audit_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    neg = [r for r in rows if cases.get(r["question"], {}).get("irrelevant")]
    if not args.all:
        neg = neg[: args.limit]
    print(f"待判 {len(neg)} 条负样本")

    st = get_settings()
    llm = ChatOpenAI(
        model="deepseek-v4.1-flash",
        base_url=st.llm_base_url,
        api_key=st.llm_api_key.get_secret_value(),
        temperature=0,
    )

    results = []
    for r in neg:
        case = cases[r["question"]]
        # 机械预检：角标越界
        nums = [int(x) for x in re.findall(r"\[(\d+)\]", r["answer"])]
        max_n = len(r["sources"])
        over = sorted({n for n in nums if n < 1 or n > max_n})
        prompt = f"用户问题：{r['question']}\n\n" + build_prompt(r["answer"], r["sources"])
        resp = llm.invoke([SystemMessage(content=JUDGE_SYSTEM), HumanMessage(content=prompt)])
        parsed = parse_json(resp.content) or {"verdict": "ERROR", "reason": resp.content[:100], "fake_citations": []}
        verdict = "FAIL" if over else parsed.get("verdict", "ERROR")
        results.append({
            "case_id": case["id"],
            "question": r["question"],
            "verdict": verdict,
            "mechanical_over": over,
            "judge_verdict": parsed.get("verdict"),
            "fake_citations": parsed.get("fake_citations", []),
            "reason": parsed.get("reason", ""),
        })
        print(f"  {case['id']:<9} {verdict:<5} {parsed.get('reason', '')[:52]}")

    out = OUT_DIR / date.today().isoformat() / f"{date.today().isoformat()}-in-domain-judge.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    import csv
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)

    print("\n" + "=" * 60)
    ok = sum(1 for r in results if r["verdict"] == "PASS")
    print(f"来源纪律 PASS = {ok}/{len(results)}   FAIL = {len(results) - ok}/{len(results)}")
    print(f"明细: {out}")


if __name__ == "__main__":
    main()
