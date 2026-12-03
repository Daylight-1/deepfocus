"""token 计数（cl100k_base 近似）。

2026-11-30 从 `services/rag/splitter.py` 提出来：Agent 的历史预算也要数 token，
但 `agent/` 不该反向依赖 RAG 服务（那会把整条 RAG 依赖带进 Agent 层）。
`splitter.py` 继续 re-export `count_tokens`，老调用方（store / precheck / 校准脚本）不受影响。

实测偏差（`scripts/precheck/calibrate_tokenizer.py`，2026-11-16 对 text-embedding-v3 测得；
换 v4 后没重测，但同是 Qwen 系分词，量级应该相近）：
    中文散文 +21% / 代码块 -17% / 表格 -8% / 混合全文 +4%
    整批真实 chunk 抽样 25 条合计 +8.8%
也就是纯中文会被高估、纯代码会被低估，混在一起的块最准。

⚠️ 这里数的是 **cl100k 近似值**，不是 DeepSeek 实际分词。做预算时按它卡、
再留 20% 余量；别拿它当计费依据。
"""

from functools import lru_cache
import logging

import tiktoken

logger = logging.getLogger(__name__)


@lru_cache
def _get_encoder():
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception as exc:  # noqa: BLE001
        # 容器/内网可能拿不到 openaipublic 的编码文件；预算不能因此把整轮打挂。
        # 回退到“4 字符约 1 token”的粗估，偏保守，仍能防历史无限膨胀。
        logger.warning("tiktoken 编码加载失败，回退字符估算法: %s", exc)
        return None


def count_tokens(text: str) -> int:
    """数 token（cl100k_base 近似）。空串返回 0；加载失败时按 4 字符≈1 token。"""
    if not text:
        return 0
    encoder = _get_encoder()
    if encoder is None:
        return max(1, (len(text) + 3) // 4)
    return len(encoder.encode(text))
