"""收工写作节点：把决策给出的「要点」写成正文，逐 token 流给前端。

为什么单独一个节点（2026-11-27）：
  ① 图能自解释 —— 读图就知道"决策完还要写一次才结束"，而不是藏在 chat_model 函数体里；
  ② 可单独评测 —— "写作质量"与"决策质量"能分开归因（P5 要的就是这个）；
  ③ 可单独加约束 —— 想给写作设超时 / 温度 / 重试，有地方加。

⚠️ 这一次调用**不要** bind_tools、**不要**结构化 —— 我们要的就是正文 text 流。
"""

from __future__ import annotations

import logging
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent import llm as llm_module
from deepfocus.agent.context import AgentContext
from deepfocus.agent.multi_agent import enabled as multi_agent_enabled
from deepfocus.agent.prompts import FINAL_SYSTEM, HISTORY_CONTEXT, QUIZ_EXPLAIN_SYSTEM
from deepfocus.agent.state import ChatState

logger = logging.getLogger(__name__)


async def write_answer(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["reviewer"]]:
    """按 `state["final_outline"]` 写正文。

    两条路（2026-12-09）：
      - **多智能体关（默认）**：真流式，边写边推 delta（token 级体验，基线不变）；
      - **多智能体开**：写成 `answer_draft` 但**不推给前端**，交给 reviewer 审；
        通过后才作为最终回答一次性推出去（reviewer 里做）。
        为什么：审稿在写作之后，如果先流出去、审不过再重写，用户会先读到废稿，
        最后看到的是一段"废稿 + 重写"拼接（外部审查 #7）。
        业界同样这么做：Claude 的 thinking 只传签名不传正文；LangGraph 的 Executor+Critic
        把草稿存在 `final_report` 字段、而不是 `messages[-1]`，审过才当最终输出。
      ⚠️ 讲评轮（`quiz_feedback`）保持流式：那条路径 reviewer 直接放行（`goto="accept"`），
        走非流式就没人推正文了。
    """
    model = runtime.context.llm or llm_module.get_chat_model()
    outline = (state.get("final_outline") or "").strip()
    needs_review = multi_agent_enabled() and not state.get("quiz_feedback")
    logger.debug("write_answer: needs_review=%s", needs_review)   # 每轮都打 info 太吵

    # 讲评轮（用户刚答完卡片）：用专门的提示词 + 一条"任务消息"，
    # 把「怎么讲」和「讲什么」分开 —— 混在一起时模型会把指令当内容复述，
    # 实测正文开头变成 "thinking 用户要求…"（草稿）。
    if state.get("quiz_feedback"):
        # ⚠️ 讲评轮**不带历史**：历史里是"出了题、去卡片作答"的话头，
        # 模型会顺着它继续讲"出了 1 道题…"，而不是讲这道题的答案（实测两轮）。
        msgs = [
            SystemMessage(content=QUIZ_EXPLAIN_SYSTEM),
            HumanMessage(content=f"【这道题】\n{outline}".strip()),
        ]
    else:
        system_text = FINAL_SYSTEM.format(outline=outline)
        summary = (state.get("history_summary") or "").strip()
        if summary:
            # 压缩后旧轮原文不在了：摘要必须进写作提示，否则收工那一步会"忘掉前情"
            system_text = f"{HISTORY_CONTEXT.format(summary=summary).strip()}\n\n{system_text}"
        msgs = [SystemMessage(content=system_text), *state["messages"]]

    if needs_review:
        # 非流式：只生成、不推、也不进 messages（草稿状态只活在 state 里）
        response = await model.ainvoke(msgs)
        draft = response.content if isinstance(response.content, str) else str(response.content)
        draft = (draft or "").strip() or outline
        return Command(update={"answer_draft": draft}, goto="reviewer")

    parts: list[str] = []
    async for ch in model.astream(msgs):
        if isinstance(ch.content, str) and ch.content:
            parts.append(ch.content)

    text = "".join(parts) or outline      # 空流兜底：宁可返回要点，也不给用户空白
    # 写完先进 reviewer（2026-12-08）：它审不过会带着理由回 chat_model 重来；
    # flag 关时 reviewer 立刻放行到 accept，单 Agent 路径不受影响。
    return Command(update={"messages": [AIMessage(content=text)]}, goto="reviewer")