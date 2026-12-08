"""Agent 的提示词资产（纯文本，不含逻辑）。

按用途分文件：
    chat.py       对话侧（旧 RAG 路径 SYSTEM/RAG/NO_RAG + 工具模式 AGENT_PROMPT）
    react.py      一步决策（REACT_SYSTEM_PROMPT）
    final.py      收工写作（FINAL_SYSTEM）
    task.py       任务合同抽取（TASK_SPEC_SYSTEM）
    quiz.py       AI 出题（QUIZ_SYSTEM / QUIZ_USER）
    retrieval.py  检索链路（REWRITE_PROMPT / RERANK_PROMPT）

⚠️ **所有提示词都必须放这里**，不要写在 service / node 里（2026-11-28 约定）。
组装（拼今天日期、记忆块、工具清单）在 `agent/nodes/system.py` ——
那里才允许依赖 state / context / tools。
"""

from deepfocus.agent.prompts.chat import (
    AGENT_PROMPT,
    NO_RAG_PROMPT,
    RAG_PROMPT,
    SYSTEM_PROMPT,
)
from deepfocus.agent.prompts.final import FINAL_SYSTEM
from deepfocus.agent.prompts.history import (
    HISTORY_CONTEXT,
    HISTORY_SUMMARY_SYSTEM,
    HISTORY_SUMMARY_USER,
)
from deepfocus.agent.prompts.react import REACT_SYSTEM_PROMPT
from deepfocus.agent.prompts.quiz import (
    CALC_JUDGE_SYSTEM,
    CALC_JUDGE_USER,
    QUIZ_CALC_SYSTEM,
    QUIZ_EXPLAIN_SYSTEM,
    QUIZ_FILL_SYSTEM,
    QUIZ_MULTIPLE_SYSTEM,
    QUIZ_SHORT_SYSTEM,
    QUIZ_SYSTEM,
    QUIZ_TRUE_FALSE_SYSTEM,
    QUIZ_USER,
    SHORT_JUDGE_SYSTEM,
    SHORT_JUDGE_USER,
)
from deepfocus.agent.prompts.retrieval import RERANK_PROMPT, REWRITE_PROMPT
from deepfocus.agent.prompts.multi_agent import PLANNER_SYSTEM, REVIEWER_SYSTEM
from deepfocus.agent.prompts.task import TASK_SPEC_SYSTEM

__all__ = [
    "AGENT_PROMPT",
    "FINAL_SYSTEM",
    "HISTORY_CONTEXT",
    "HISTORY_SUMMARY_SYSTEM",
    "HISTORY_SUMMARY_USER",
    "NO_RAG_PROMPT",
    "RAG_PROMPT",
    "CALC_JUDGE_SYSTEM",
    "CALC_JUDGE_USER",
    "QUIZ_CALC_SYSTEM",
    "QUIZ_EXPLAIN_SYSTEM",
    "QUIZ_FILL_SYSTEM",
    "QUIZ_MULTIPLE_SYSTEM",
    "QUIZ_SHORT_SYSTEM",
    "QUIZ_SYSTEM",
    "QUIZ_TRUE_FALSE_SYSTEM",
    "QUIZ_USER",
    "SHORT_JUDGE_SYSTEM",
    "SHORT_JUDGE_USER",
    "REACT_SYSTEM_PROMPT",
    "RERANK_PROMPT",
    "REWRITE_PROMPT",
    "SYSTEM_PROMPT",
    "TASK_SPEC_SYSTEM",
]