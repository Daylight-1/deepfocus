"""图的节点层（2026-11-27 从单个 nodes.py 拆开）。

一个节点一个文件，读名字就知道它干什么：
    dispatch     入口：校验 context + 清零本轮计数
    chat_model   决策：结构化走一步（调一个工具 / 收工）
    write_answer 收工写作：把要点写成正文（真流式）
    accept       验收：按 TaskSpec 检查，失败最多修 1 次
    after_tools  记账：收引用 + 判预算（不判断答案好坏）
    fallback     兜底：一句固定话术
    system       提示词组装（唯一允许依赖 state/context/tools 的提示词代码）
    common       共用常量（MAX_TOOL_ROUNDS / CITE_TOOLS / FALLBACK_TEXT）与小工具

⚠️ 模型工厂走 `deepfocus.agent.llm` 模块属性（`llm_module.get_chat_model()`），
不在 import 时绑定函数 —— 否则测试没法 monkeypatch（会把真模型调起来花钱）。
"""

from deepfocus.agent.nodes.accept import accept
from deepfocus.agent.nodes.after_tools import after_tools, current_turn, merge_cited
from deepfocus.agent.nodes.chat_model import chat_model
from deepfocus.agent.nodes.common import (
    CITE_TOOLS,
    FALLBACK_TEXT,
    MAX_TOOL_ROUNDS,
    emit_thought,
    today_line,
)
from deepfocus.agent.nodes.dispatch import dispatch
from deepfocus.agent.nodes.fallback import fallback
from deepfocus.agent.nodes.planner import planner
from deepfocus.agent.nodes.reviewer import reviewer
from deepfocus.agent.nodes.system import chat_system, react_system, tool_catalog
from deepfocus.agent.nodes.write_answer import write_answer

__all__ = [
    "CITE_TOOLS",
    "FALLBACK_TEXT",
    "MAX_TOOL_ROUNDS",
    "accept",
    "after_tools",
    "chat_model",
    "chat_system",
    "current_turn",
    "dispatch",
    "emit_thought",
    "fallback",
    "merge_cited",
    "planner",
    "react_system",
    "reviewer",
    "today_line",
    "tool_catalog",
    "write_answer",
]