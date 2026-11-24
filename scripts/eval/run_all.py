"""评测回归门禁：跑检索层 → 对比基线 → 输出退出码。

只做编排，不改任何现有评测逻辑：
  默认只跑 check_retrieval（离线、便宜）
  --online 才额外跑 audit_answers / ragas_eval / in_domain_judge（会花 LLM 额度）

退出码：
  0 = 全部通过
  1 = 有指标退化
  2 = 无法比较或运行失败（数据集变了 / 脚本失败 / 基线缺失）
"""

import argparse
import json
import os
import subprocess
import sys

try:
    sys.stdout.reconfigure(errors="replace")  # Windows GBK 控制台：遇到 ⚠ 等字符会崩
except Exception:
    pass
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
# 门禁必须和「线上真实行为」用同一口径，否则基线和生产各说各话。
# RAG_SECTION_EXPAND 只写在 .env 里，先灌进进程环境再读。
load_dotenv(ROOT / ".env", override=False)

RESULTS_DIR = ROOT / "eval" / "rag" / "results"
BASELINE = ROOT / "eval" / "rag" / "baseline.json"
CHECK_RETRIEVAL = ROOT / "scripts" / "eval" / "check_retrieval.py"
AUDIT_ANSWERS = ROOT / "scripts" / "eval" / "audit_answers.py"
RAGAS_EVAL = ROOT / "scripts" / "eval" / "ragas_eval.py"
IN_DOMAIN_JUDGE = ROOT / "scripts" / "eval" / "in_domain_judge.py"

# 越高越好。negative_filter_rate_* 是“检索层挡住了多少”，也是越高越好。
HIGHER_IS_BETTER = (
    "chunk_recall_at_4",
    "chunk_recall_at_6",
    "chunk_coverage_at_4",
    "chunk_coverage_at_6",
    "chunk_all_hit_at_4",
    "chunk_all_hit_at_6",
    "document_recall_at_4",
    "document_recall_at_6",
    "negative_filter_rate_in_domain",
    "negative_filter_rate_cross_domain",
)

# 越低越好。当前没有这类指标；保留结构，避免以后把方向写反。
LOWER_IS_BETTER = ()

JUDGED_METRICS = HIGHER_IS_BETTER + LOWER_IS_BETTER

# 单个指标的特殊容忍度；没列的用 CLI --tolerance。
TOLERANCES: dict[str, float] = {
    "chunk_recall_at_6": 0.02,
    "chunk_coverage_at_6": 0.02,
    "chunk_all_hit_at_6": 0.02,
}


def compare_metrics(base: dict, now: dict, tolerances: dict) -> list[dict]:
    """返回退化项列表；指标只在一边存在或值为 None 时跳过，不判退化。"""
    regressions: list[dict] = []
    for metric in JUDGED_METRICS:
        if metric not in base or metric not in now:
            continue
        base_value = base.get(metric)
        now_value = now.get(metric)
        if base_value is None or now_value is None:
            continue
        if not isinstance(base_value, (int, float)) or not isinstance(now_value, (int, float)):
            continue

        # 统一成“退化方向的下降量”：越高越好的指标看 base-now，越低越好的看 now-base。
        delta = (
            base_value - now_value
            if metric in HIGHER_IS_BETTER
            else now_value - base_value
        )
        if delta > tolerances[metric]:
            regressions.append(
                {
                    "metric": metric,
                    "base": base_value,
                    "now": now_value,
                    "delta": round(delta, 4),
                }
            )
    return regressions


def run_script(path: Path, extra: list[str]) -> int:
    if not path.exists():
        print(f"[gate] 脚本不存在：{path}")
        return 2
    cmd = [sys.executable, str(path), *extra]
    print(f"\n$ {' '.join(cmd)}", flush=True)
    return subprocess.run(cmd, cwd=ROOT).returncode


def write_gate(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def print_table(base: dict, now: dict, regressions: list[dict]) -> None:
    failed = {r["metric"] for r in regressions}
    print("\n" + "=" * 82)
    print(f"{'指标':<38} {'基线':>9} {'本次':>9} {'差值':>9}  判定")
    print("-" * 82)
    for metric in JUDGED_METRICS:
        base_value = base.get(metric)
        now_value = now.get(metric)
        if base_value is None and now_value is None:
            continue
        if base_value is None:
            print(f"{metric:<38} {'N/A':>9} {now_value:>9.4f} {'—':>9}  N/A(新增)")
            continue
        if now_value is None:
            print(f"{metric:<38} {base_value:>9.4f} {'N/A':>9} {'—':>9}  N/A(缺失)")
            continue
        delta = (
            base_value - now_value
            if metric in HIGHER_IS_BETTER
            else now_value - base_value
        )
        verdict = "FAIL" if metric in failed else "PASS"
        print(f"{metric:<38} {base_value:>9.4f} {now_value:>9.4f} {delta:>+9.4f}  {verdict}")
    print("=" * 82)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="评测回归门禁")
    parser.add_argument("--tag", default="gate", help="本次实验名，用于检索结果文件名")
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="把本次检索结果写成新基线（显式操作，绝不自动调用）",
    )
    parser.add_argument(
        "--online",
        action="store_true",
        help="额外跑答案审计 / RAGAS / 引用纪律（会花 LLM 额度）",
    )
    parser.add_argument("--tolerance", type=float, default=0.02, help="绝对容忍度，默认 0.02")
    parser.add_argument(
        "--allow-dataset-change",
        action="store_true",
        help="数据集指纹变了也继续比（默认不允许）",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    today = date.today().isoformat()
    run_id = f"{today}-{args.tag}"
    run_dir = RESULTS_DIR / "runs" / today
    result_path = run_dir / f"{run_id}.json"
    gate_path = run_dir / f"{today}-gate.json"

    print(f"[gate] 运行检索层：{run_id}", flush=True)
    # 回填开关来自 .env 的 RAG_SECTION_EXPAND，这里跟着走：
    # 开 = 按名次盲扩 top1（与生产一致，不看标注锚点）；关 = 纯 top-6
    retrieval_args = ["--tag", args.tag]
    if os.getenv("RAG_SECTION_EXPAND", "0") == "1":
        retrieval_args += [
            "--expand-mode", "top1",
            "--expand-select", "blind",
            "--expand-window", os.getenv("RAG_SECTION_EXPAND_WINDOW", "1"),
            "--expand-total", os.getenv("RAG_SECTION_EXPAND_TOTAL", "4"),
            "--expand-per-hit", os.getenv("RAG_SECTION_EXPAND_PER_HIT", "3"),
        ]
        print("[gate] 口径：按节回填开（blind top1）", flush=True)
    else:
        print("[gate] 口径：纯 top-6（回填关）", flush=True)
# 精排：生产开了就必须在门禁里也开着，否则门禁测的不是线上配置
    if os.getenv("RAG_RERANK", "0") == "1":
        retrieval_args += ["--rerank"]
        print("[gate] 口径：精排开（qwen rerank）", flush=True)

    rc = run_script(CHECK_RETRIEVAL, retrieval_args)
    if rc != 0:
        print(f"[gate] check_retrieval 失败，退出码 {rc}")
        return 2

    if not result_path.exists():
        print(f"[gate] 找不到结果文件：{result_path}")
        return 2
    current = json.loads(result_path.read_text(encoding="utf-8"))
    metrics_now = current.get("metrics", {})
    dataset_now = current.get("dataset", {})

    if args.update_baseline:
        baseline = {
            "run_id": current.get("run_id", run_id),
            "updated_at": today,
            "dataset": {
                "sha256_16": dataset_now.get("sha256_16"),
                "git_commit": dataset_now.get("git_commit"),
            },
            "metrics": metrics_now,
            "notes": (
                "按节回填（父子块）上线后的基线：k=6、min_score=0.5、"
                f"RAG_SECTION_EXPAND={'1（blind top1, window='
                + os.getenv('RAG_SECTION_EXPAND_WINDOW', '2') + '）'
                if os.getenv('RAG_SECTION_EXPAND', '0') == '1' else '0（纯 top-6）'}"
            ),
        }
        BASELINE.write_text(
            json.dumps(baseline, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"[gate] 基线已写入：{BASELINE}")
        print(f"[gate] chunk_recall_at_6 = {metrics_now.get('chunk_recall_at_6')}")
        return 0

    if not BASELINE.exists():
        print(f"[gate] 基线不存在：{BASELINE}；先跑 --update-baseline")
        return 2
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    metrics_base = baseline.get("metrics", {})
    dataset_base = baseline.get("dataset", {})

    base_sha = dataset_base.get("sha256_16")
    now_sha = dataset_now.get("sha256_16")
    if base_sha and now_sha and base_sha != now_sha:
        print(f"[gate] [warn] 数据集指纹变化：{base_sha} -> {now_sha}")
        if not args.allow_dataset_change:
            write_gate(
                gate_path,
                {
                    "run_id": current.get("run_id", run_id),
                    "baseline_run_id": baseline.get("run_id"),
                    "passed": False,
                    "regressions": [],
                    "metrics_now": metrics_now,
                    "metrics_base": metrics_base,
                    "error": "dataset fingerprint changed",
                },
            )
            print("[gate] 默认不允许数据集变化；要比较请加 --allow-dataset-change")
            print(f"[gate] 门禁结果：{gate_path}")
            return 2
        print("[gate] --allow-dataset-change：继续比较，但数字仍可能不可比")

    effective_tolerances = {metric: args.tolerance for metric in JUDGED_METRICS}
    effective_tolerances.update(TOLERANCES)
    regressions = compare_metrics(metrics_base, metrics_now, effective_tolerances)

    print_table(metrics_base, metrics_now, regressions)
    write_gate(
        gate_path,
        {
            "run_id": current.get("run_id", run_id),
            "baseline_run_id": baseline.get("run_id"),
            "passed": not regressions,
            "regressions": regressions,
            "metrics_now": metrics_now,
            "metrics_base": metrics_base,
        },
    )
    print(f"[gate] 门禁结果：{gate_path}")
    print(f"[gate] {'PASS' if not regressions else 'FAIL'}，退化 {len(regressions)} 项")

    if args.online:
        online_commands = [
            (
                AUDIT_ANSWERS,
                ["--base", "http://127.0.0.1:8010", "--all", "--tag", f"{args.tag}-answers"],
                "答案审计",
            ),
            (
                RAGAS_EVAL,
                ["--all", "--tag", f"{args.tag}-ragas"],
                "RAGAS",
            ),
            (IN_DOMAIN_JUDGE, ["--all", "--tag", f"{args.tag}-judge"], "引用纪律"),
        ]
        for path, extra, label in online_commands:
            print(f"\n[gate] 在线层：{label}")
            rc = run_script(path, extra)
            if rc != 0:
                print(f"[gate] 在线层 {label} 失败，退出码 {rc}")
                return 2

    return 1 if regressions else 0


if __name__ == "__main__":
    raise SystemExit(main())
