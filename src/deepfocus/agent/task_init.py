"""任务初始化：把用户这句话变成 TaskSpec（任务合同）。

原则：
- 简单问答：用轻量默认合同，不额外调模型；
- 多步/写操作：结构化输出抽合同，失败就用默认合同兜底；
- 只负责“建合同”，不执行、不验收。
"""

from __future__ import annotations

import logging

from langchain_core.messages import HumanMessage, SystemMessage

from deepfocus.agent import llm as llm_module
from deepfocus.agent.context import AgentContext
from deepfocus.agent.prompts import TASK_SPEC_SYSTEM
from deepfocus.agent.state import ChatState
from deepfocus.agent.task import (
    TaskSpecDraft,
    default_task_spec,
    spec_from_draft,
)

logger = logging.getLogger(__name__)

# 出现这些词，认为可能是多步/写操作，值得抽合同
_COMPLEX_MARKERS = (
    "写",
    "改",
    "删",
    "排",
    "计划",
    "合并",
    "整理",
    "总结",
    "出题",
    "保存",
    "新建",
    "多篇",
    "三天",
    "3天",
)


def is_complex_task(text: str) -> bool:
    """粗判是否值得抽 TaskSpec；宁可多抽一次，也不要把写操作当闲聊。"""
    text = (text or "").strip()
    return any(marker in text for marker in _COMPLEX_MARKERS)


def _last_human_text(state: ChatState) -> str:
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage):
            content = message.content
            return content if isinstance(content, str) else str(content)
    return ""


async def build_task_spec(state: ChatState, ctx: AgentContext) -> dict | None:
    """返回 TaskSpec 的 dict；None = 本轮不需要合同（例如讲评轮）。"""
    if not ctx.tool_mode or state.get("quiz_feedback"):
        return None

    text = _last_human_text(state)
    if not text:
        return None
    if not is_complex_task(text):
        return default_task_spec(text).model_dump()

    try:
        model = ctx.llm or llm_module.get_chat_model()
        draft = await model.with_structured_output(TaskSpecDraft).ainvoke(
            [SystemMessage(content=TASK_SPEC_SYSTEM), HumanMessage(content=text)]
        )
        if not isinstance(draft, TaskSpecDraft):
            draft = TaskSpecDraft.model_validate(draft)
        if draft.needs_clarification:
            logger.info("TaskSpec 需要澄清：%s", draft.clarification[:200])
        return spec_from_draft(draft, fallback_text=text).model_dump()
    except Exception as exc:  # noqa: BLE001
        # 抽合同失败不能拖垮整轮：退化成轻量合同，后续 accept 仍会兜底
        logger.warning("TaskSpec 抽取失败，回退默认合同: %s", exc)
        return default_task_spec(text).model_dump()


__all__ = ["build_task_spec", "is_complex_task"]