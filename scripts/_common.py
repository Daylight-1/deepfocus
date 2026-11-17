"""scripts/ 共用的小工具。"""

from pathlib import Path

from deepfocus.core.config import get_rag_settings


def resolve_corpus(arg: Path | None) -> Path:
    """语料目录：命令行优先，其次 .env 里的 RAG_CORPUS_DIR。

    仓库里不写死任何本地路径——别人的机器上没有你那个目录。
    """
    corpus = arg or get_rag_settings().corpus_dir
    if not corpus:
        raise SystemExit("未指定语料目录：用 --corpus，或在 .env 里配 RAG_CORPUS_DIR")
    if not corpus.is_dir():
        raise SystemExit(f"语料目录不存在：{corpus}")
    return corpus
