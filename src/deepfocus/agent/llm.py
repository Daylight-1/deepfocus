from functools import lru_cache

from langchain_openai import ChatOpenAI
from langchain_openai.chat_models import base as _oai_base

from deepfocus.core.config import get_settings

# ⭐ 2026-11-26：qwen 的流式响应里带 `reasoning_content`（思考过程），
# 但 langchain_openai 的 delta 转换器只认 content/tool_calls，会把它丢掉。
# 这里包一层，把它塞进 additional_kwargs，后面就能当 SSE 事件推给前端。
_orig_convert_delta = _oai_base._convert_delta_to_message_chunk


def _convert_delta_with_reasoning(_dict, default_class):
    chunk = _orig_convert_delta(_dict, default_class)
    reasoning = _dict.get("reasoning_content")
    if reasoning:
        chunk.additional_kwargs = {
            **(chunk.additional_kwargs or {}),
            "reasoning_content": reasoning,
        }
    return chunk


_oai_base._convert_delta_to_message_chunk = _convert_delta_with_reasoning


THINKING_BUDGET = {"off": 0, "low": 1024, "medium": 4096, "high": 8192}


def _thinking_body(level: str | None) -> dict:
    """思考强度 → extra_body。

    off 真的关掉（enable_thinking=False）；其余给 thinking_budget。
    未知值按 medium 处理，不要因为前端传了个怪值就整轮 400。
    """
    level = (level or "medium").lower()
    budget = THINKING_BUDGET.get(level, THINKING_BUDGET["medium"])
    if budget <= 0:
        return {"enable_thinking": False}
    return {"enable_thinking": True, "thinking_budget": budget}


def build_chat_model(
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    temperature: float | None = None,
    thinking_level: str | None = None,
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
        extra_body=_thinking_body(thinking_level),
    )


@lru_cache
def get_chat_model()->ChatOpenAI:
    """生成用的模型：写回答、写摘要、跑 Agent 的 tool loop。"""
    settings=get_settings()
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        temperature=settings.llm_temperature,
        # 打开思考模式：qwen3 系列会先输出 reasoning_content，再给正文
        extra_body=_thinking_body(None),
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
