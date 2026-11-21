"""用 Ragas 评答案质量（faithfulness / answer_relevancy / context_precision）

输入不用重新跑对话 —— 直接读之前存档的审计结果：
  eval/rag/results/2026-11-20-full-answer-audit.jsonl
每条里有 question / answer / sources（含原文前 600 字）。

为什么用 Ragas：
  这几个指标判的是「答案的每一句能不能在资料里找到依据」，
  字符串匹配做不到 —— 实测 rag-010 明明答对却算 0/2 覆盖。

用法：
  uv run python scripts/eval/ragas_eval.py --limit 3      # 先试 3 条
  uv run python scripts/eval/ragas_eval.py --all          # 全量 43 条
"""

import argparse
import json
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

from deepfocus.agent.llm import get_chat_model
from deepfocus.core.config import get_rag_settings, get_settings

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "eval" / "rag" / "results" / "audit" / "2026-11-20-full-answer-audit.jsonl"
OUT_DIR = ROOT / "eval" / "rag" / "results" / "ragas"


def load_samples() -> list[SingleTurnSample]:
    samples = []
    for line in AUDIT.read_text(encoding="utf-8").splitlines():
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--tag", default="ragas")
    args = ap.parse_args()

    samples = load_samples()
    if not args.all:
        samples = samples[: args.limit]
    print(f"待评 {len(samples)} 条（有资料、有答案的题；负样本跳过）")

    llm = LangchainLLMWrapper(get_chat_model())
    settings, rag = get_settings(), get_rag_settings()
    emb = LangchainEmbeddingsWrapper(
        OpenAIEmbeddings(
            model=rag.embedding_model,
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key.get_secret_value(),
            check_embedding_ctx_length=False,   # DashScope 不支持 OpenAI 的 tokenize 预检
        )
    )

    result = evaluate(
        dataset=EvaluationDataset(samples=samples),
        metrics=[faithfulness, answer_relevancy],
        llm=llm,
        embeddings=emb,
    )

    df = result.to_pandas()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{date.today().isoformat()}-{args.tag}.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")

    print("\n" + "=" * 54)
    for col in df.columns:
        if col in ("user_input", "response", "retrieved_contexts"):
            continue
        try:
            vals = df[col].dropna()
            print(f"  {col:<24} 均值 {vals.mean():.4f}   n={len(vals)}")
        except Exception:  # noqa: BLE001
            pass
    print(f"\n明细: {out}")


if __name__ == "__main__":
    main()
