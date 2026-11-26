"""记忆层的类型与预算常量（纯数据，不碰 DB）。

三层的语义（2026-11-26 定）：
    global  —— 跨空间：用户偏好、身份、长期目标
    space   —— 只在某个空间内：这个空间的科目、进度结论、决策
    session —— 只在本会话内：本轮结论、待办

⚠️ 记忆是"提炼后的一句话"，**不存原文**；原文在 df_message / checkpoint 里。
"""

from __future__ import annotations

from typing import Literal

Scope = Literal["global", "space", "session"]
Kind = Literal["fact", "preference", "decision", "episode"]

SCOPES: tuple[str, ...] = ("global", "space", "session")
KINDS: tuple[str, ...] = ("fact", "preference", "decision", "episode")

# —— 注入预算（按字符粗算：中文 1 字 ≈ 1 token 量级，够用且实现简单）——
# 配额参考主流做法（system/任务/对话/事实各占一块），我们只切出"记忆"这一块：
GLOBAL_LIMIT = 5        # 最多几条全局记忆
SPACE_LIMIT = 8         # 最多几条空间记忆
SESSION_LIMIT = 3       # 最多几条会话记忆
GLOBAL_CHARS = 300      # 三层各自的字符上限
SPACE_CHARS = 800
SESSION_CHARS = 300

# 冲突判定：同作用域内相似度 ≥ 该值 → 认为是同一条事实，走"更新"而不是"新增"
SIMILAR_THRESHOLD = 0.92

# 记忆内容长度上限（一句话，不写小作文）
CONTENT_MAX_CHARS = 200