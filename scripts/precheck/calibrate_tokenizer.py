"""tokenizer 校准：对比 cl100k_base 估算 vs DashScope 实际计费。

为什么需要：切分按 token 控制长度，用的是 tiktoken 的 cl100k_base，
但真正吃文本的是 text-embedding-v3。两者分词不同，偏差多大必须实测，
不能拍脑袋写"10% 以内"。

用法：cd /e/DeepFocus && .venv/Scripts/python.exe scripts/precheck/calibrate_tokenizer.py
"""

import re
from pathlib import Path

from openai import OpenAI

from deepfocus.core.config import get_rag_settings, get_settings
from deepfocus.services.rag import count_tokens, load_documents


def collect_samples() -> dict[str, str]:
    """从真实语料取四类切片，比人工构造的样本更有代表性。"""
    corpus = get_rag_settings().corpus_dir
    if not corpus:
        raise SystemExit("未配置 RAG_CORPUS_DIR")
    docs = {d["source_name"]: d["content"] for d in load_documents(Path(corpus))}

    prose_doc = next(c for n, c in docs.items() if "03_State" in n)
    table_doc = next(c for n, c in docs.items() if "00_教材总目录" in n)

    code_match = re.search(r"```python\n(.*?)```", prose_doc, re.S)
    code = code_match.group(1)[:1000] if code_match else ""

    table = "\n".join(line for line in table_doc.splitlines() if line.strip().startswith("|"))[:1000]

    no_code = re.sub(r"```.*?```", "", prose_doc, flags=re.S)
    prose = "\n".join(line for line in no_code.splitlines() if not line.strip().startswith("|"))
    prose = prose[300:1100]

    return {
        "中文散文": prose,
        "代码块": code,
        "表格": table,
        "混合全文": prose_doc[:1000],
    }


def main() -> None:
    settings = get_settings()
    rag_settings = get_rag_settings()
    client = OpenAI(
        api_key=settings.llm_api_key.get_secret_value(),
        base_url=settings.llm_base_url,
    )

    print(f"模型: {rag_settings.embedding_model}\n")
    print(f"{'样本':<10}{'真实':>6}{'cl100k':>8}{'偏差':>9}{'字符':>7}")
    print("-" * 42)

    dim = 0
    for name, text in collect_samples().items():
        resp = client.embeddings.create(
            model=rag_settings.embedding_model, input=[text]
        )
        real = resp.usage.total_tokens
        est = count_tokens(text)
        dim = len(resp.data[0].embedding)
        print(f"{name:<10}{real:>6}{est:>8}{(est - real) / real:>+9.1%}{len(text):>7}")

    print(f"\n向量维度: {dim}（期望 1024）")


if __name__ == "__main__":
    main()
