"""用 Ragas 评答案质量（faithfulness / answer_relevancy）

输入不用重新跑对话 —— 直接读之前存档的审计结果：
  eval/rag/results/audit/<date>-<tag>.jsonl
每条里有 question / answer / sources（含原文前 600 字）。

为什么用 Ragas：
  这几个指标判的是「答案的每一句能不能在资料里找到依据」，
  字符串匹配做不到 —— 实测 rag-010 明明答对却算 0/2 覆盖。

用法：
  uv run python scripts/eval/ragas_eval.py --limit 3
  uv run python scripts/eval/ragas_eval.py --all --repeat 3
"""

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from langchain_openai import OpenAIEmbeddings
from ragas import EvaluationDataset, evaluate
from ragas.dataset_schema import SingleTurnSample
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import answer_relevancy, faithfulness

# DeepSeek 开启 thinking 时只允许 n=1；answer_relevancy 默认采样 3 次会 400
answer_relevancy.strictness = 1

from deepfocus.agent.llm import get_judge_model
from deepfocus.core.config import get_rag_settings, get_settings

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "eval" / "rag" / "datasets" / "rag-cases-v2.jsonl"
AUDIT_DIR = ROOT / "eval" / "rag" / "results" / "audit"
OUT_DIR = ROOT / "eval" / "rag" / "results" / "ragas"
RUNS_DIR = ROOT / "eval" / "rag" / "results" / "runs"


def load_samples(audit_path: Path) -> list[SingleTurnSample]:
    samples = []
    for line in audit_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if not r.get("sources") or not r.get("answer"):
            continue          # 负样本没有资料，这几个指标不适用
        samples.append(
            SingleTurnSample(
                user_input=r["question"],
                response=r["answer"],
                retrieved_contexts=[s["content"] for s in r["sources"]],
            )
        )
    return samples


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


def metric_means(df) -> dict[str, float]:
    out: dict[str, float] = {}
    for col in df.columns:
        if col in ("user_input", "response", "retrieved_contexts"):
            continue
        try:
            vals = df[col].dropna()
        except Exception:  # noqa: BLE001
            continue
        if len(vals):
            out[col] = round(float(vals.mean()), 4)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--audit", default="2026-11-20-full-answer-audit.jsonl",
                    help="读哪份答案文件")
    ap.add_argument("--repeat", type=int, default=1, help="跑几轮 RAGAS")
    ap.add_argument("--tag", default="ragas")
    args = ap.parse_args()
    repeat = max(1, args.repeat)

    audit_path = AUDIT_DIR / args.audit
    samples = load_samples(audit_path)
    if not args.all:
        samples = samples[: args.limit]
    print(f"待评 {len(samples)} 条（有资料、有答案的题；负样本跳过）× {repeat} 轮")

    # 判分用独立模型（JUDGE_MODEL），与生成模型解耦：
    # 生成可以换便宜的，尺子必须固定，否则历史 faithfulness 不可比。
    judge = get_judge_model()
    print(f"判分模型：{judge.model_name}（生成模型：{get_settings().llm_model}）")
    llm = LangchainLLMWrapper(judge)
    settings, rag = get_settings(), get_rag_settings()
    emb = LangchainEmbeddingsWrapper(
        OpenAIEmbeddings(
            model=rag.embedding_model,
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key.get_secret_value(),
            check_embedding_ctx_length=False,   # DashScope 不支持 OpenAI 的 tokenize 预检
        )
    )

    run_id = f"{date.today().isoformat()}-{args.tag}"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    per_run: list[dict] = []
    for run in range(1, repeat + 1):
        result = evaluate(
            dataset=EvaluationDataset(samples=samples),
            metrics=[faithfulness, answer_relevancy],
            llm=llm,
            embeddings=emb,
        )
        df = result.to_pandas()
        csv_path = OUT_DIR / f"{run_id}-run{run}.csv"
        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        metrics = metric_means(df)
        per_run.append({
            "run": run,
            "n": len(samples),
            "metrics": metrics,
            "csv": csv_path.name,
        })
        print(f"\nrun {run}: " + "  ".join(f"{k}={v:.4f}" for k, v in metrics.items()))

    metric_names = sorted({key for item in per_run for key in item["metrics"]})
    def agg(fn):
        return {
            name: round(fn([item["metrics"][name] for item in per_run if name in item["metrics"]]), 4)
            for name in metric_names
            if any(name in item["metrics"] for item in per_run)
        }

    summary = {
        "run_id": run_id,
        "git_commit": git_commit(),
        "dataset_sha256_16": dataset_sha256_16(),
        "audit_file": audit_path.name,
        "repeat": repeat,
        "per_run": per_run,
        "mean": agg(statistics.mean),
        "min": agg(min),
        "max": agg(max),
    }
    out_dir = RUNS_DIR / date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_json = out_dir / f"{run_id}.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n" + "=" * 54)
    for name in metric_names:
        vals = [item["metrics"][name] for item in per_run if name in item["metrics"]]
        if vals:
            print(f"  {name:<24} mean={statistics.mean(vals):.4f}  min={min(vals):.4f}  max={max(vals):.4f}")
    print(f"\n汇总: {out_json}")


if __name__ == "__main__":
    main()
