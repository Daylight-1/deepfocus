"""计划类工具（给模型看的合同），实现在 `services/agent/toolbox/plan.py`。

为什么只有 3 个、没有单独的"新建/修改"：对模型来说那两件事分不清（都是把这周安排存下来），
合成 `save_plan`，同周就覆盖、新周就新建。

⭐ 确认策略（2026-11-25 用户定）：**只读工具不打扰用户；改数据（`save_plan`）和删数据（`delete_plan`）
都必须人工确认**。两处都用 `interrupt` 硬停——让模型"先问一句"是软约束（它可能直接调），`interrupt` 是硬停。
⚠️ 代价与边界见 `PITFALLS.md` #28：工具内中断恢复时，同批其他工具会重跑一次（只读，无害；
写工具因此必须是幂等的——`save_plan` 同周覆盖、`delete_plan` 二次返回 `PLAN_NOT_FOUND`，都满足）。
"""

from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import interrupt
from pydantic import Field

from deepfocus.agent.context import AgentContext
from datetime import date, timedelta

from deepfocus.core.exceptions import ToolArgsInvalid, UserCancelled
from deepfocus.schemas.plan import PlanDay


def _decision_of(raw) -> tuple[bool, str]:
    """把 `interrupt()` 的 resume 值统一成 (是否同意, 拒绝理由)。

    为什么要兼容三种形态：
      True / False                        ← 老调用、已有的工具测试
      {"decision": "approve"}             ← 新协议（聊天确认卡）
      {"decision": "reject", "message": "周三别排我最累"}
    拒绝理由要回灌给模型 —— 只是"不存"的话，模型不知道该怎么改，只会原样再来一遍。
    """
    if isinstance(raw, dict):
        decision = str(raw.get("decision") or "").strip().lower()
        message = str(raw.get("message") or "").strip()
        return decision in {"approve", "ok", "yes", "true"}, message
    return bool(raw), ""


def _thread_id_from(runtime) -> str | None:
    """从框架的 `config` 里取会话 id。

    为什么不放进工具 schema：模型会瞎填，而且它本来就有标准来源（调用方传的
    `config["configurable"]["thread_id"]`，和 checkpoint 用同一个）。取不到就返回 `None`，
    **不抛异常**——前端直接调 CRUD 那条路本来就没有会话。
    """
    configurable = (getattr(runtime, "config", None) or {}).get("configurable") or {}
    raw = configurable.get("thread_id")
    return str(raw) if raw is not None else None


@tool
async def save_plan(
    week_start: Annotated[str, Field(description="计划起始周，必须是周一，格式 YYYY-MM-DD")],
    days: Annotated[
        list[PlanDay],
        Field(
            description="每天的安排，1~7 项；每一项都要带 detail（具体学什么章节/知识点）"
        ),
    ],
    note: Annotated[str, Field(max_length=120, description="汇总说明，如「总计 8.2 小时」")] = "",
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """保存用户某一周的学习计划（**保存前系统会弹确认卡**）。

    什么时候用：**只要排出了一版具体安排（哪几天、每天什么科目多久），就直接调用它提交**。
    用户点确认卡上的「确认保存」才真正落库；点了「不要这版」会把理由回给你，你据此重排。
    ⚠️ 不要只在回复里列完草案、然后问"要保存吗"——那等于多问一轮，确认这件事由系统负责。
    什么时候别用：用户只是在问"该学什么"、还没形成具体安排的时候——先排方案。
    ⚠️ 同一周重复保存会**覆盖**旧计划（旧的标记为已替换），回复时要告诉用户。
    用户拒绝确认时返回 `status=denied` + `USER_CANCELLED`，`error.message` 里是理由，
    按理由重排一版再提交；**不要**把同一版原样再交一次。
    """
    cleaned = [d.model_dump(mode="json") for d in days]

    # ⭐ 落库前先在工具层挡住三类错误（模型最容易犯的）：日期不是周一、日期在过去、单日超 8 小时。
    # 这些不抛异常，而是返回 denied + 明确 hint —— 模型能看懂并自己改，比整轮失败好。
    today = date.today()
    next_monday = today + timedelta(days=((7 - today.weekday()) % 7 or 7))
    try:
        start = date.fromisoformat(str(week_start))
    except ValueError:
        return {
            "status": "denied",
            "error": {"code": ToolArgsInvalid.code, "message": f"week_start 不是合法日期：{week_start}"},
            "hint": f"今天 {today}，最近的下周一是 {next_monday}（格式 YYYY-MM-DD）。",
        }
    if start.weekday() != 0:
        return {
            "status": "denied",
            "error": {"code": ToolArgsInvalid.code, "message": f"week_start {start} 不是周一"},
            "hint": f"必须用周一。今天 {today}，最近的下周一是 {next_monday}。",
        }
    if start < today - timedelta(days=7):
        return {
            "status": "denied",
            "error": {"code": ToolArgsInvalid.code, "message": f"week_start {start} 在过去"},
            "hint": f"今天 {today}，请用 {next_monday} 或之后的那一周。",
        }
    for d in cleaned:
        total = sum(int(item.get("minutes") or 0) for item in d.get("items") or [])
        if total > 480:
            return {
                "status": "denied",
                "error": {
                    "code": ToolArgsInvalid.code,
                    "message": f"{d.get('date')} 单日合计 {total} 分钟，超过 480 分钟上限",
                },
                "hint": "把单日压到 8 小时以内；如果要学很久，拆到多天或提醒用户强度偏高。",
            }

    # ⭐ 改数据必须先让人点头（2026-11-25）：interrupt 是硬停，图会停在等人回话。
    # 载荷对齐 `API.md` §2.1 的 pending_approval：question + draft，前端拿 draft 就能直接渲染这一版计划。
    raw = interrupt(
        {
            "action": "save_plan",
            "week_start": week_start,
            "question": f"确认保存「{week_start}」这一周的计划吗？同一周会覆盖旧版。",
            "draft": {"week_start": week_start, "days": cleaned, "note": note},
        }
    )
    approved, reason = _decision_of(raw)
    if not approved:
        return {
            "status": "denied",
            "error": {"code": UserCancelled.code, "message": reason or "用户取消了保存"},
            # 理由要能让模型看见：只看到"被拒绝"它会原样再排一遍
            "hint": (
                "用户拒绝了这版。按他给的理由改；没给理由就先问清要改什么，别把同一版再提交一次。"
                if reason
                else "用户没给理由。先问一句「哪里不合适」，别把同一版再提交一次。"
            ),
        }

    # `thread_id`（= 会话 id）**绝不进 schema**——取法见 `_thread_id_from`。
    # 计划记录靠它回指"是哪个会话生成的"，和 checkpoint 的 thread 严格对齐。
    return await runtime.context.toolbox.save_plan(
        week_start, cleaned, note, thread_id=_thread_id_from(runtime)
    )


@tool
async def list_plans(
    limit: Annotated[int, Field(ge=1, le=20, description="最多取几条，默认 5")] = 5,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """查看用户已有的学习计划（含历史版本）。

    什么时候用：排新计划前先看看上一周排了什么；用户问"我这周的计划是什么"。
    什么时候别用：用户问的是学习内容或进度——那要走 search_notes / get_study_stats。
    """
    return await runtime.context.toolbox.list_plans(limit)


@tool
async def delete_plan(
    plan_id: Annotated[int, Field(description="要删除的计划 id，必须来自 list_plans 的返回")],
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """删除一份学习计划（**删除前会请用户确认**）。

    什么时候用：用户明确说"这份计划不要了/删掉"。
    什么时候别用：用户只是想改内容——用 save_plan 覆盖，不要先删再建。
    用户拒绝确认时返回 `status=denied` + `USER_CANCELLED`，此时**不要重试**，
    问清楚他到底想删哪一份（或是不是不想删）。
    """
    # ⭐ 不可逆操作先确认：interrupt 是硬停（图停在这里等人回话），
    # 让模型"问一句"是软约束（它可能直接调）。
    raw = interrupt(
        {
            "action": "delete_plan",
            "plan_id": plan_id,
            "question": f"确认删除计划 #{plan_id} 吗？删除后无法恢复。",
        }
    )
    approved, reason = _decision_of(raw)
    if not approved:
        return {
            "status": "denied",
            "error": {"code": UserCancelled.code, "message": reason or "用户取消了删除"},
            "hint": "用户拒绝了删除。别重试；他要删的是哪一份，先问清楚。",
        }
    return await runtime.context.toolbox.delete_plan(plan_id)