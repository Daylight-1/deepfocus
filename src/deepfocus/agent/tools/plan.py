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
from deepfocus.core.exceptions import UserCancelled
from deepfocus.schemas.plan import PlanDay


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
    days: Annotated[list[PlanDay], Field(description="每天的安排，1~7 项")],
    note: Annotated[str, Field(max_length=120, description="汇总说明，如「总计 8.2 小时」")] = "",
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """保存用户某一周的学习计划（**保存前会请用户确认**）。

    什么时候用：用户确认了某版计划之后，把这版落库。
    什么时候别用：用户只是问"该学什么"还没定下来的时候——先给方案，别急着写库。
    ⚠️ 同一周重复保存会**覆盖**旧计划（旧的标记为已替换），回复时要告诉用户。
    用户拒绝确认时返回 `status=denied` + `USER_CANCELLED`，此时**不要重试**，问清楚还要不要存。
    """
    cleaned = [d.model_dump(mode="json") for d in days]

    # ⭐ 改数据必须先让人点头（2026-11-25）：interrupt 是硬停，图会停在等人回话。
    # 载荷对齐 `API.md` §2.1 的 pending_approval：question + draft，前端拿 draft 就能直接渲染这一版计划。
    approved = interrupt(
        {
            "action": "save_plan",
            "week_start": week_start,
            "question": f"确认保存「{week_start}」这一周的计划吗？同一周会覆盖旧版。",
            "draft": {"week_start": week_start, "days": cleaned, "note": note},
        }
    )
    if not approved:
        return {
            "status": "denied",
            "error": {"code": UserCancelled.code, "message": "用户取消了保存"},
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
    approved = interrupt(
        {
            "action": "delete_plan",
            "plan_id": plan_id,
            "question": f"确认删除计划 #{plan_id} 吗？删除后无法恢复。",
        }
    )
    if not approved:
        return {
            "status": "denied",
            "error": {"code": UserCancelled.code, "message": "用户取消了删除"},
        }
    return await runtime.context.toolbox.delete_plan(plan_id)