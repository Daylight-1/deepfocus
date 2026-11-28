"""学习计划的数据访问层。

**用户走 HTTP、Agent 走工具，但两者共用这一份 SQL**（2026-11-25 定的）：
    前端 POST /plans ─┐
                      ├─→ services/plan_service ─→ 这里 ─→ df_study_plan
    Agent 工具 ───────┘

所以这里不放任何业务判断（能不能改、该不该覆盖、幂等怎么做），只有单表读写；
事务由调用方（service）负责，这里只 `flush` 不 `commit`。
"""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.plan import StudyPlan


async def get_by_id(db: AsyncSession, user_id: int, plan_id: int) -> StudyPlan | None:
    """按 id 取计划。⚠️ 必须带 user_id：不带就是跨租户读。"""
    stmt = select(StudyPlan).where(StudyPlan.id == plan_id, StudyPlan.user_id == user_id)
    return (await db.execute(stmt)).scalar_one_or_none()


async def get_active(db: AsyncSession, user_id: int, week_start) -> StudyPlan | None:
    """取某周**生效中**的计划（status='approved'）。"""
    stmt = select(StudyPlan).where(
        StudyPlan.user_id == user_id,
        StudyPlan.week_start == week_start,
        StudyPlan.status == "approved",
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_active(
    db: AsyncSession, user_id: int, space_id: int | None = None, subject_id: int | None = None
) -> Sequence[StudyPlan]:
    """取所有生效计划（按起始日倒序）。**选哪一个**由 service 决定 —— 按天算之后，
    "当前计划"要看区间是否覆盖今天，光靠 SQL 排序定不了（end 存在 jsonb 里）。
    """
    stmt = select(StudyPlan).where(
        StudyPlan.user_id == user_id, StudyPlan.status == "approved"
    )
    if space_id is not None:
        stmt = stmt.where(StudyPlan.space_id == space_id)
    if subject_id is not None:
        stmt = stmt.where(StudyPlan.subject_id == subject_id)
    stmt = stmt.order_by(StudyPlan.week_start.desc(), StudyPlan.id.desc()).limit(20)
    return (await db.execute(stmt)).scalars().all()


async def get_latest_active(
    db: AsyncSession, user_id: int, space_id: int | None = None
) -> StudyPlan | None:
    """最近一份生效计划（按起始日倒序）。

    ⚠️ 只作兜底：按天算之后"当前计划"应该是**覆盖今天**的那份，
    用 `plan_service.get_current()` 的选取逻辑，别直接用它。
    """
    plans = await list_active(db, user_id, space_id=space_id)
    return plans[0] if plans else None


async def list_by_user(
    db: AsyncSession,
    user_id: int,
    limit: int = 20,
    space_id: int | None = None,
    subject_id: int | None = None,
) -> Sequence[StudyPlan]:
    """按周倒序取最近若干份计划（含历史 superseded）；space_id 给了就只取该空间。"""
    stmt = select(StudyPlan).where(StudyPlan.user_id == user_id)
    if space_id is not None:
        stmt = stmt.where(StudyPlan.space_id == space_id)
    if subject_id is not None:
        stmt = stmt.where(StudyPlan.subject_id == subject_id)
    stmt = (
        stmt
        .order_by(StudyPlan.week_start.desc(), StudyPlan.id.desc())
        .limit(limit)
    )
    return (await db.execute(stmt)).scalars().all()


async def create(
    db: AsyncSession,
    user_id: int,
    space_id: int,
    week_start,
    days: list,
    note: str = "",
    thread_id: str | None = None,
    subject_id: int | None = None,
) -> StudyPlan:
    plan = StudyPlan(
        user_id=user_id,
        space_id=space_id,
        week_start=week_start,
        days=days,
        note=note,
        thread_id=thread_id,
        subject_id=subject_id,
    )
    db.add(plan)
    await db.flush()
    await db.refresh(plan)
    return plan


async def update_fields(
    db: AsyncSession,
    plan: StudyPlan,
    *,
    days: list | None = None,
    note: str | None = None,
) -> StudyPlan:
    """只更新正文和备注；状态流转不在这里做（那是 service 的规则）。

    ⚠️ 函数名故意叫 `update_fields` 而不是 `update`：
    叫 `update` 会遮蔽 `from sqlalchemy import update`，`supersede_active` 里那句
    `update(StudyPlan)` 就会调到这个函数上（实测报 `update() missing 1 required positional argument`）。
    ruff 的 F811 会抓，但不如一开始就不撞名。
    """
    if days is not None:
        plan.days = days
    if note is not None:
        plan.note = note
    await db.flush()
    await db.refresh(plan)
    return plan


async def delete(db: AsyncSession, plan: StudyPlan) -> None:
    await db.delete(plan)
    await db.flush()


async def supersede_active(
    db: AsyncSession, user_id: int, space_id: int, week_start
) -> int:
    """把该周所有 approved 计划改成 superseded，返回被替换的条数。

    用一条 bulk UPDATE 而不是"先查再逐条改"：
    ① 少一次往返；② 不会出现"查到两条 approved（并发破坏）时只改了一条"。
    """
    result = await db.execute(
        sql_update(StudyPlan)
        .where(
            StudyPlan.user_id == user_id,
            StudyPlan.space_id == space_id,
            StudyPlan.week_start == week_start,
            StudyPlan.status == "approved",
        )
        .values(status="superseded")
    )
    return result.rowcount or 0