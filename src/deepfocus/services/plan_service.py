"""学习计划（**用户侧**）的业务规则层。

⭐ 分层（2026-11-25 定稿）：

    前端 /plans 接口 ─→ 本文件（plan_service）────────┐
                                                      ├─→ repositories/plan_repo.py ─→ df_study_plan
    Agent 计划工具 ─→ services/agent/toolbox/plan.py ─┘

**共享点是 `plan_repo`（数据库 CRUD），不是这一层。**
Agent 侧有自己的一份服务（三态包装、留痕、删除前的 interrupt 确认），不依赖这里的规则——
所以改用户侧的流程不会顺手改坏 Agent，反之亦然。

那什么必须在两边一致？只有一条不变量：**一个用户一周只能有一份生效计划**。
它沉在数据库层（部分唯一索引 `(user_id, week_start) where status='approved'` +
`plan_repo.supersede_active`），不靠两条链各自自觉。

事务边界在这层：一个业务动作 = 一个事务（这里 `commit`，repo 只 `flush`）。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import PlanConflict, PlanNotFound
from deepfocus.models.plan import StudyPlan
from deepfocus.repositories import plan_repo
from deepfocus.services.space_service import ensure_default_space


async def save_plan(
    db: AsyncSession,
    user_id: int,
    *,
    space_id: int | None = None,
    week_start,
    days: list[dict],
    note: str = "",
    thread_id: str | None = None,
) -> StudyPlan:
    """保存某一周的计划。**幂等**：同周已有生效计划 → 旧计划转 superseded，再插新的一份。

    为什么用"覆盖"而不是"新建"：
        用户的心智是"这周的计划长这样"，不是"我有 5 个版本"。同周重复保存应该更新那一份，
        而不是堆出 5 条记录让前端自己挑。
    为什么不能只 UPDATE 旧行：
        要保留历史（哪一版被替换了、什么时候换的），所以旧行留成 `superseded`。

    并发兜底：唯一索引 `(user_id, week_start) where status='approved'` 保证即使两个请求
    同时进来，也只会有一份生效计划；后到的那个会在 UPDATE/INSERT 时撞约束，由中间件转成 409。
    """
    # 调用方可能给字符串（脚本/工具），而库列是 Date —— 不统一就会在 supersede 时炸
    if isinstance(week_start, str):
        week_start = date.fromisoformat(week_start)
    if space_id is None:
        space_id = (await ensure_default_space(db, user_id)).id
    subject_id = await _infer_subject(db, user_id, space_id, days)
    await plan_repo.supersede_active(db, user_id, space_id, week_start)
    plan = await plan_repo.create(
        db, user_id, space_id, week_start, days, note=note, thread_id=thread_id,
        subject_id=subject_id,
    )
    await db.commit()
    await db.refresh(plan)
    return plan


async def update_plan(
    db: AsyncSession,
    user_id: int,
    plan_id: int,
    *,
    days: list[dict] | None = None,
    note: str | None = None,
) -> StudyPlan:
    """修改一份**生效中**的计划。

    只能改 approved：改一份已经 superseded 的历史计划没有意义，
    而且会让"哪份是当前计划"变得含糊。要回到历史版本，就是再 save 一次。
    """
    plan = await plan_repo.get_by_id(db, user_id, plan_id)
    if plan is None:
        raise PlanNotFound(f"计划「{plan_id}」不存在")
    if plan.status != "approved":
        raise PlanConflict(f"计划「{plan_id}」已被替换（{plan.status}），不能修改")

    await plan_repo.update_fields(db, plan, days=days, note=note)
    await db.commit()
    await db.refresh(plan)
    return plan


async def delete_plan(db: AsyncSession, user_id: int, plan_id: int) -> None:
    plan = await plan_repo.get_by_id(db, user_id, plan_id)
    if plan is None:
        raise PlanNotFound(f"计划「{plan_id}」不存在")
    await plan_repo.delete(db, plan)
    await db.commit()


async def list_plans(
    db: AsyncSession,
    user_id: int,
    limit: int = 20,
    space_id: int | None = None,
    subject_id: int | None = None,
) -> Sequence[StudyPlan]:
    return await plan_repo.list_by_user(
        db, user_id, limit, space_id=space_id, subject_id=subject_id
    )


async def get_current(
    db: AsyncSession, user_id: int, space_id: int | None = None, subject_id: int | None = None
) -> StudyPlan | None:
    """「当前计划」= 覆盖今天的那份；没有就取最近一份未来计划；再没有就取最近一份过去的。

    为什么不能只按起始日倒序：按天算之后，一份计划可能横跨 30 天，
    起始日更大不代表它"更当前"（实测：11-28 起 10 天的计划，被 11-30 起 7 天的旧计划盖住了）。
    """
    plans = await plan_repo.list_active(db, user_id, space_id=space_id, subject_id=subject_id)
    if not plans:
        return None

    today = date.today()

    def span(p) -> tuple[date, date]:
        start = p.week_start
        days = p.days or []
        end = start + timedelta(days=max(0, len(days) - 1))
        return start, end

    covering = [p for p in plans if span(p)[0] <= today <= span(p)[1]]
    if covering:
        return max(covering, key=lambda p: p.week_start)

    upcoming = [p for p in plans if span(p)[0] > today]
    if upcoming:
        return min(upcoming, key=lambda p: p.week_start)

    return max(plans, key=lambda p: p.week_start)


async def _infer_subject(db: AsyncSession, user_id: int, space_id: int, days: list[dict]) -> int | None:
    """从计划条目推断科目：**所有条目是同一个科目名**才挂靠，混合科目留未分类。

    为什么不要求模型传 subject_id：条目里已经写了科目名（`items[].subject`），
    再让模型传一遍就是重复信息，还可能和条目对不上。
    """
    from deepfocus.repositories import subject_repo

    names = {
        (item.get("subject") or "").strip()
        for day in (days or [])
        for item in (day.get("items") or [])
        if (item.get("subject") or "").strip()
    }
    if len(names) != 1:
        return None
    name = next(iter(names))[:30]
    subject = await subject_repo.get_by_name(db, user_id, space_id, name)
    return subject.id if subject is not None else None
