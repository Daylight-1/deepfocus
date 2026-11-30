"""运维接口：只给"看系统状态"用，不涉及业务数据修改。

⚠️ 现在没有独立的 admin 权限体系，用的是 X-User-Id 头 ——
   也就是说每个人只能看自己的指标。这在单用户阶段够用，
   真上多租户要加权限校验（否则任何人都能看到别人的调用量）。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import get_db
from deepfocus.deps import get_current_user_id
from deepfocus.services import metrics_service

router = APIRouter()


@router.get("/metrics")
async def get_metrics(
    hours: int = Query(24, ge=1, le=720, description="统计窗口（小时），默认 24，最长 30 天"),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """检索层运维指标快照。

    返回分位数、三态分布、失败率、零召回率、上下文统计，以及人话结论（health）。
    """
    return await metrics_service.rag_metrics(db, user_id, hours)


@router.get("/metrics/tools")
async def get_tool_metrics(
    hours: int = Query(24, ge=1, le=720, description="统计窗口（小时），默认 24，最长 30 天"),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """Agent 工具调用的运维指标（2026-11-30）。

    返回总调用量、分位数、ok/empty/degraded/denied 分布、按工具分组的明细，
    以及人话结论（health）。`denied` 是用户取消，不是故障。
    """
    return await metrics_service.tool_metrics(db, user_id, hours)
