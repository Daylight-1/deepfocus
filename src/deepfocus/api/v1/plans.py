"""学习计划接口（前端用）。

⚠️ 与 `API.md` §2.2 / §2.3 的 `generate` / `confirm` 的区别：
    - 那两个是 **AI 生成** 计划（SSE + 中断确认），走图
    - 这里的 CRUD 是 **用户直接读写** 计划，不经过模型
    两条路最终都落到 `services/plan_service.py`，所以数据永远一致。

Agent 侧的计划工具在 `services/agent/toolbox/plan.py`。
⭐ **两条链共享的是 `repositories/plan_repo.py`（数据库 CRUD），不是这里的 service** ——
各自的事务、各自的规则，改一边不会顺手改坏另一边。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import get_db
from deepfocus.deps import get_current_user_id
from deepfocus.schemas.plan import PlanCreate, PlanCurrentOut, PlanOut, PlanUpdate
from deepfocus.services import plan_service

router = APIRouter()


def _to_days(payload: PlanCreate | PlanUpdate) -> list[dict] | None:
    """pydantic 模型 → JSONB 要存的 list[dict]。"""
    if payload.days is None:
        return None
    return [d.model_dump(mode="json") for d in payload.days]


@router.get("", response_model=list[PlanOut])
async def list_plans(
    limit: int = Query(20, ge=1, le=100),
    space_id: int | None = Query(None, description="只看某个空间的计划；不传=全部"),
    subject_id: int | None = Query(None, description="只看某个科目的计划"),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    plans = await plan_service.list_plans(
        db, user_id, limit, space_id=space_id, subject_id=subject_id
    )
    return [PlanOut.from_model(p) for p in plans]


@router.get("/current", response_model=PlanCurrentOut)
async def current_plan(
    space_id: int | None = Query(None, description="这个空间当前生效的计划"),
    subject_id: int | None = Query(None, description="这个科目当前生效的计划"),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    plan = await plan_service.get_current(
        db, user_id, space_id=space_id, subject_id=subject_id
    )
    if plan is None:
        # 契约要求：没有生效计划时返回 {"plan_id": null}，不是 404
        return PlanCurrentOut()
    out = PlanOut.from_model(plan)
    return PlanCurrentOut(**out.model_dump())


@router.post("", response_model=PlanOut, status_code=201)
async def save_plan(
    payload: PlanCreate,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """保存某一周的计划。

    ⚠️ **幂等**：同一 `week_start` 已有生效计划时会覆盖它（旧的转 superseded），
    不会堆出多份。所以前端"新建"和"编辑后保存"用同一个接口即可。
    """
    plan = await plan_service.save_plan(
        db,
        user_id,
        space_id=payload.space_id,
        week_start=payload.start_date,   # 列名历史原因：这里承载「计划起始日」
        days=_to_days(payload),
        note=payload.note,
    )
    return PlanOut.from_model(plan)


@router.patch("/{plan_id}", response_model=PlanOut)
async def update_plan(
    plan_id: int,
    payload: PlanUpdate,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    plan = await plan_service.update_plan(
        db, user_id, plan_id, days=_to_days(payload), note=payload.note
    )
    return PlanOut.from_model(plan)


@router.delete("/{plan_id}", status_code=204)
async def delete_plan(
    plan_id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    await plan_service.delete_plan(db, user_id, plan_id)
    return None
