import asyncio
from functools import lru_cache

from openai import AsyncOpenAI

from deepfocus.core.config import RagSettings, get_rag_settings, get_settings
from deepfocus.core.exceptions import UpstreamError

EMBED_API_MAX_BATCH_SIZE = 10  # DashScope API 上限，不作为可调运行参数


@lru_cache
def get_embed_client() -> AsyncOpenAI:
    """照 get_chat_model 的套路：进程内复用一个 client，它自带连接池。"""
    settings = get_settings()
    return AsyncOpenAI(
        api_key=settings.llm_api_key.get_secret_value(),
        base_url=settings.llm_base_url,
    )


async def embed_texts(
    texts: list[str], settings: RagSettings | None = None
) -> tuple[list[list[float]], int]:
    """批量转向量，按返回 index 保证向量顺序与输入一致。

    settings 可注入：单测时传一个 RagSettings(embedding_model=...) 就能绕开 .env，
    和 split_document 的接口保持一致。
    """
    if not texts:
        return [], 0

    rag_settings = settings or get_rag_settings()
    client = get_embed_client()
    semaphore = asyncio.Semaphore(rag_settings.embed_concurrency)
    batches = [
        texts[i : i + EMBED_API_MAX_BATCH_SIZE]
        for i in range(0, len(texts), EMBED_API_MAX_BATCH_SIZE)
    ]

    async def run_batch(batch: list[str]) -> tuple[list[list[float]], int]:
        async with semaphore:
            last_err: Exception | None = None
            for attempt in range(rag_settings.embed_max_attempts):
                try:
                    response = await client.embeddings.create(
                        model=rag_settings.embedding_model, input=batch
                    )
                    rows = sorted(response.data, key=lambda row: row.index)
                    return (
                        [row.embedding for row in rows],
                        response.usage.total_tokens,
                    )
                except Exception as err:
                    last_err = err
                    if attempt < rag_settings.embed_max_attempts - 1:
                        await asyncio.sleep(2**attempt)
            raise UpstreamError(
                f"embedding 服务连续 {rag_settings.embed_max_attempts} 次失败，"
                f"请检查额度或网络（{type(last_err).__name__}）"
            ) from last_err

    results = await asyncio.gather(*(run_batch(batch) for batch in batches))
    vectors = [vector for batch_vectors, _ in results for vector in batch_vectors]
    total_tokens = sum(tokens for _, tokens in results)
    return vectors, total_tokens
