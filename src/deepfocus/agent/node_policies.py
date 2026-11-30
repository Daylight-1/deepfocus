"""节点级容错/缓存策略（2026-11-30）。

原则：
  - **只给纯 LLM 节点加重试**（chat_model / generate_type）：重试不会重复写库；
  - **有副作用的节点不重试**：tools（写库/删笔记）、after_tools（推 SSE）、write_answer（流式输出）；
  - **只给纯计算节点加缓存**：quiz 的 plan / validate；它们只看 state、无副作用；
  - LLM 节点不缓存：LangGraph 默认 cache key 只哈希节点输入，不含 `context`（memory/llm/user），
    缓存会跨用户串答案。
"""

from langgraph.types import CachePolicy, RetryPolicy

# 只重试瞬时错误（连接/超时/5xx）；ValueError / 参数错误不重试
LLM_RETRY = RetryPolicy(
    max_attempts=3,
    initial_interval=0.5,
    backoff_factor=2.0,
    max_interval=8.0,
    jitter=True,
)

# 纯计算节点：同样输入直接复用，避免重复校验/分配
PURE_CACHE = CachePolicy(ttl=600)