from functools import lru_cache

from langchain_openai import ChatOpenAI

from deepfocus.core.config import get_settings


def build_chat_model(
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    temperature: float | None = None,
) -> ChatOpenAI:
    """按「用户自己的 Key / base_url / model」造一个模型实例（BYOK）。

    不缓存：Key 是每次请求从设置里取的，缓存会把 A 用户的 Key 复用给 B 用户。
    """
    settings = get_settings()
    return ChatOpenAI(
        model=model or settings.llm_model,
        api_key=api_key or settings.llm_api_key,
        base_url=base_url or settings.llm_base_url,
        temperature=settings.llm_temperature if temperature is None else temperature,
    )


@lru_cache
def get_chat_model() -> ChatOpenAI:
    """生成用的模型：写回答、跑 Agent 的 tool loop。

    ⚠️ 2026-11-27 下线"思考"整套：
      生成模型换成 deepseek-v4.1-flash-1017（不回 reasoning_content），
      所以 `enable_thinking` / `thinking_budget` 不再传，reasoning 的 delta 补丁也删了。
      要恢复：把这段历史从 git 里翻出来（55eadd7 之前的 `_convert_delta_with_reasoning`）。
    """
    settings = get_settings()
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        temperature=settings.llm_temperature,
    )


@lru_cache
def get_judge_model() -> ChatOpenAI:
    """判分用的模型：RAGAS 的 faithfulness / answer_relevancy 拿它算。

    为什么和生成模型分开（2026-11-23）：
    faithfulness 与回答长度强负相关（实测 −0.58）。生成模型换成回答更短的
    （qwen4-max → qwen3.7-plus，实测均长 1052 → 573 字），分数会自己「涨」上去，
    但那是尺子变了、不是答得更准。所以**判分器锁死**，生成模型随便换，
    这样跨模型的历史分数仍然可比。

    JUDGE_MODEL 不填就回退 LLM_MODEL（等价于拆分前的行为）。
    """
    settings = get_settings()
    return ChatOpenAI(
        model=settings.judge_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        temperature=settings.judge_temperature,
    )