"""多智能体最小版（2026-12-08）：planner 拆步骤 → executor 干活 → reviewer 审草稿。

为什么只做两个角色、而且默认关：
    这套系统已经有 TaskSpec（合同）/ taskplan（步骤）/ accept（程序验收）/ supervisor（管控），
    再加"三个自由对话的 Agent"只会把同一条链讲两遍。这里补的是**两个真正缺的位置**：
      - planner：开始干之前**先想清顺序**（现在 task_init 只抽合同，不排执行顺序）；
      - reviewer：写完之后**换个视角看一遍**（accept 只做程序检查，判断不了"答非所问/没依据"）。

⭐ 边界（面试被问"为什么不做 swarm"就答这三条）：
    1. 角色固定两个，默认 `AGENT_MULTI_AGENT_ENABLED=false`；
    2. handoff 有界：reviewer 打回最多 1 次（`AGENT_REVIEW_MAX_ROUNDS`），再不过就交给 accept；
    3. 两个节点**始终注册在图里**，flag 关时是"立刻放行"的空转，不是死节点 ——
       这样图形状恒定（9 节点），也没有"注册了但接线不到"的摆件。

本模块只做三件事：结构化契约、调一次模型、把结果渲染成提示词。不碰 DB、不碰图。
"""

from __future__ import annotations

import logging
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from deepfocus.core.config import get_agent_settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- 结构化契约


class PlanStep(BaseModel):
    """planner 拆出来的一步。"""

    todo: str = Field(max_length=80, description="这一步要做什么，一句话，动词开头")
    tools: list[str] = Field(default_factory=list, max_length=3, description="这一步打算用哪些工具（可为空）")


class PlanDraft(BaseModel):
    goal: str = Field(default="", max_length=120, description="这一轮要达成的结果，一句话")
    steps: list[PlanStep] = Field(default_factory=list, max_length=6)
    stop_when: str = Field(default="", max_length=120, description="什么条件下可以收工，一句话")


class ReviewVerdict(BaseModel):
    """reviewer 的判定。"""

    verdict: Literal["pass", "revise"] = "pass"
    issues: list[str] = Field(default_factory=list, max_length=5, description="具体问题，每条一句话")
    fix_hint: str = Field(default="", max_length=200, description="怎么改，一句话；pass 时留空")


# ---------------------------------------------------------------- 提示词（正文在 prompts/multi_agent.py）


def enabled() -> bool:
    """flag 每次现读：改 .env 只需重启，不用改代码（AGENT.md §5.8 的教训）。"""
    return bool(get_agent_settings().multi_agent_enabled)


def max_review_rounds() -> int:
    return int(get_agent_settings().review_max_rounds)


# ---------------------------------------------------------------- 调模型


async def build_plan(
    model: BaseChatModel,
    *,
    system: str,
    user_text: str,
    tool_names: list[str],
) -> PlanDraft | None:
    """让 planner 拆一次步骤。失败返回 None（降级成"不规划"，绝不阻塞这一轮）。"""
    try:
        structured = model.with_structured_output(PlanDraft, method="function_calling")
        draft = await structured.ainvoke(
            [
                SystemMessage(content=system),
                HumanMessage(content=f"可用工具：{'、'.join(tool_names) or '（无）'}\n\n用户请求：{user_text}"),
            ]
        )
    except Exception:  # noqa: BLE001 —— 规划是加分项，挂了就跳过
        logger.warning("planner 失败，本轮不规划", exc_info=True)
        return None
    if not isinstance(draft, PlanDraft):
        try:
            draft = PlanDraft.model_validate(draft)
        except Exception:  # noqa: BLE001
            return None
    if not draft.steps:
        return None
    return draft


async def review_draft(
    model: BaseChatModel,
    *,
    system: str,
    user_text: str,
    answer: str,
    task_block: str,
    plan_block: str,
    tool_summary: str,
) -> ReviewVerdict | None:
    """让 reviewer 审一遍草稿。失败返回 None（当作通过：审查器挂了不能让这一轮失败）。"""
    try:
        structured = model.with_structured_output(ReviewVerdict, method="function_calling")
        verdict = await structured.ainvoke(
            [
                SystemMessage(content=system),
                HumanMessage(
                    content=(
                        f"【用户请求】\n{user_text}\n\n"
                        f"【任务合同】\n{task_block or '（无）'}\n\n"
                        f"【执行计划】\n{plan_block or '（无）'}\n\n"
                        f"【本轮工具调用】\n{tool_summary or '（没有调用工具）'}\n\n"
                        f"【待审草稿】\n{answer}"
                    )
                ),
            ]
        )
    except Exception:  # noqa: BLE001
        logger.warning("reviewer 失败，按通过处理", exc_info=True)
        return None
    if not isinstance(verdict, ReviewVerdict):
        try:
            verdict = ReviewVerdict.model_validate(verdict)
        except Exception:  # noqa: BLE001
            return None
    return verdict


# ---------------------------------------------------------------- 渲染（注入系统提示）


def render_plan(goal: str, steps: list[dict]) -> str:
    """planner 的产物 → 系统提示里的一段（让 executor 知道"按这个顺序干"）。"""
    if not steps:
        return ""
    lines = [f"【执行计划（planner）】目标：{goal or '（未写）'}"]
    for i, step in enumerate(steps, 1):
        tools = "、".join(step.get("tools") or [])
        lines.append(f"{i}. {step.get('todo', '')}" + (f"（可用：{tools}）" if tools else ""))
    return "\n".join(lines)


def render_review_issues(issues: list[str], hint: str = "") -> str:
    """reviewer 打回的理由 → 系统提示（模型据此改，而不是瞎改）。"""
    issues = [str(x).strip() for x in (issues or []) if str(x).strip()]
    if not issues:
        return ""
    lines = ["【上一版被 reviewer 打回，按这几条改】"] + [f"- {x}" for x in issues[:5]]
    if hint:
        lines.append(f"改法建议：{hint}")
    lines.append("不要重写成另一个问题；把上面每一条都落实后再收工。")
    return "\n".join(lines)


def tool_summary(messages: list) -> str:
    """本轮工具调用摘要（reviewer 判断"有没有依据"要用）。"""
    names: list[str] = []
    for message in messages or []:
        for call in getattr(message, "tool_calls", None) or []:
            name = call.get("name") if isinstance(call, dict) else None
            if name:
                names.append(str(name))
    if not names:
        return ""
    counts: dict[str, int] = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    return "、".join(f"{k}×{v}" if v > 1 else k for k, v in counts.items())