"""记忆层（独立一层，2026-11-26）。

分层：
    services/memory/   ← 唯一做"提炼 / 写入 / 冲突 / 注入"的地方（本包）
    repositories/memory_repo.py  ← 纯 SQL
    models/memory.py             ← df_memory

边界：
    - 不 import `services/rag`（记忆是提炼结论，RAG 是资料原文，两套东西）
    - `agent/` 不 import 本包：注入文本由 service 编好后放进 `AgentContext.memory_block`

作用域：global（跨空间）/ space（本空间）/ session（本会话）。
"""

from deepfocus.services.memory import manage
from deepfocus.services.memory.inject import build_context, render_block
from deepfocus.services.memory.write import recall, remember

__all__ = ["build_context", "manage", "recall", "remember", "render_block"]