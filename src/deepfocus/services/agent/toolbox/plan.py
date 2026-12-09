"""计划类工具：保存 / 查询 / 删除。

⭐ 分层（用户 2026-11-25 定稿）：

    前端 /plans 接口 ─→ services/plan_service.py ─┐
                                                  ├─→ repositories/plan_repo.py ─→ df_study_plan
    Agent 计划工具 ──→ 本文件 ────────────────────┘

**共享点是 `plan_repo`（数据库 CRUD），不是 service**：两条链各自的事务、各自的规则。
唯一必须共享的不变量（一个用户一周只有一份生效计划）沉在数据库层：部分唯一索引
`(user_id, week_start) where status='approved'` + `plan_repo.supersede_active`。

为什么只有 3 个、没有单独的"新建/修改"：
    `create` 和 `update` 对模型来说几乎分不清（都是"把这周安排存下来"），
    两个描述会互相打架。合并成 `save_plan`，同周就覆盖、新周就新建。
"""

from __future__ import annotations

import datetime as dt
import logging
import time

from deepfocus.core.exceptions import DbUnavailable, PlanNotFound, ToolArgsInvalid
from deepfocus.repositories import plan_repo
from deepfocus.services.space_service import ensure_default_space
from deepfocus.services.agent.toolbox.base import (
    BaseTools,
    _denied,
    _degraded,
    _empty,
    _ok,
)

logger = logging.getLogger(__name__)


def _parse_start_date(raw: str) -> dt.date:
    """校验起始日：ISO 日期即可（2026-11-28 起**不再要求周一** —— 计划按天算）。"""
    try:
        return dt.date.fromisoformat(str(raw))
    except ValueError as exc:
        raise ToolArgsInvalid(f"start_date 必须是 YYYY-MM-DD：{raw!r}") from exc


def _validate_days(days: list) -> list[dict]:
    """只校验形状与上限，**不校验科目名是否已存在**（用户可能要开始学新科目）。"""
    if not days or not isinstance(days, list):
        raise ToolArgsInvalid("days 必须是非空数组")
    if len(days) > 31:
        raise ToolArgsInvalid("days 最多 31 天")

    cleaned: list[dict] = []
    for index, day in enumerate(days):
        if not isinstance(day, dict):
            raise ToolArgsInvalid(f"days[{index}] 必须是对象")
        total = 0
        for item in day.get("items") or []:
            minutes = int((item or {}).get("minutes") or 0)
            if not 15 <= minutes <= 240:
                raise ToolArgsInvalid(f"days[{index}] 单项时长 {minutes} 不在 15~240 分钟内")
            total += minutes
        if total > 480:
            raise ToolArgsInvalid(f"days[{index}] 合计 {total} 分钟超过 8 小时上限")
        cleaned.append(dict(day))
    return cleaned


class PlanTools(BaseTools):
    """计划读写。"""

    async def save_plan(
        self,
        start_date: str,
        days: list,
        note: str = "",
        thread_id: str | None = None,
    ) -> dict:
        """保存一份计划：起始日相同已有生效计划 → 旧的转 superseded，再插新的一份。

        `thread_id` 由**调用层**给（工具从 `runtime.config["configurable"]["thread_id"]` 取）：
        计划记录要能回指是哪个会话生成的，工具自己猜不出来。前端直接调 CRUD 时这里是 `None`。
        """
        started = time.perf_counter()
        args = {"start_date": start_date, "days": days, "note": note}
        denied = await self._deny_if_read_only("save_plan", args, started)
        if denied:
            return denied

        try:
            week = _parse_start_date(start_date)
            cleaned = _validate_days(days)
        except ToolArgsInvalid as exc:
            result = _denied(exc)
            await self._trace("save_plan", args, result, started)
            return result

        try:
            # 覆盖旧版 + 插入新版 + 提交必须在**同一个 session / 同一个事务**里，
            # 否则中间失败会留下"旧版已 superseded、新版没插进去"的状态
            async with self._session() as db:
                # 空间维度：优先用会话所属空间；没有（旧调用）才落默认空间
                sid = self._space_id or (await ensure_default_space(db, self._user_id)).id
                replaced = await plan_repo.supersede_active(db, self._user_id, sid, week)
                plan = await plan_repo.create(
                    db,
                    self._user_id,
                    sid,
                    week,
                    cleaned,
                    note=note or "",
                    thread_id=thread_id,  # 会话 id 由调用层传进来，工具不猜
                )
                await db.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("save_plan 落库失败", exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("save_plan", args, result, started)
            return result

        result = _ok(
            plan_id=plan.id,
            week_start=str(week),
            superseded=replaced,
            note=plan.note,
            hint="已保存。若 superseded > 0，说明覆盖了同一周的旧计划，回复时要告诉用户「已替换上一版」。",
        )
        await self._trace("save_plan", args, result, started)
        return result

    async def list_plans(self, limit: int = 5) -> dict:
        """查最近的计划（含历史版本）。"""
        started = time.perf_counter()
        limit = max(1, min(int(limit), 20))
        args = {"limit": limit}
        try:
            async with self._session() as db:
                # 空间是记忆边界：Agent 也只能看当前空间的计划，不能把别的空间带进来
                plans = await plan_repo.list_by_user(
                    db, self._user_id, limit, space_id=self._space_id
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("list_plans 查询失败", exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("list_plans", args, result, started)
            return result

        if not plans:
            result = _empty(count=0, plans=[], hint="用户还没有任何计划。")
        else:
            result = _ok(
                count=len(plans),
                plans=[
                    {
                        "plan_id": p.id,
                        "week_start": str(p.week_start),
                        "status": p.status,
                        "note": p.note or "",
                        "days": p.days,
                    }
                    for p in plans
                ],
            )
        await self._trace("list_plans", args, result, started)
        return result

    async def get_plan(self, plan_id: int) -> dict:
        """按 id 取一份计划（给任务验收用，不进模型工具目录）。

        为什么需要它：验收要判"用户刚存的那份计划对不对"，只能按 `save_plan` 返回的 id 查；
        用 `list_plans()[0]`（最近一份）会在多科目/多周时拿错对象，给出假通过或假失败。
        """
        started = time.perf_counter()
        args = {"plan_id": plan_id}
        try:
            async with self._session() as db:
                plan = await plan_repo.get_by_id(db, self._user_id, int(plan_id))
        except Exception as exc:  # noqa: BLE001
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("get_plan", args, result, started)
            return result
        if plan is None:
            result = _empty(plan=None, hint="这份计划不存在（可能已被删除或替换）")
            await self._trace("get_plan", args, result, started)
            return result
        result = _ok(
            plan={
                "plan_id": plan.id,
                "week_start": str(plan.week_start),
                "days": plan.days,
                "note": plan.note or "",
                "status": plan.status,
                "subject_id": plan.subject_id,
            }
        )
        await self._trace("get_plan", args, result, started)
        return result

    async def delete_plan(self, plan_id: int) -> dict:
        started = time.perf_counter()
        args = {"plan_id": plan_id}
        denied = await self._deny_if_read_only("delete_plan", args, started)
        if denied:
            return denied
        try:
            # 查和删在一个 session 里：否则"查到之后被别的请求删掉"的窗口会漏
            async with self._session() as db:
                plan = await plan_repo.get_by_id(db, self._user_id, plan_id)
                if plan is None or (
                    self._space_id is not None and plan.space_id != self._space_id
                ):
                    result = _denied(
                        PlanNotFound(f"计划「{plan_id}」不存在，或不属于当前空间")
                    )
                    await self._trace("delete_plan", args, result, started)
                    return result

                try:
                    await plan_repo.delete(db, plan)
                    await db.commit()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("delete_plan 删除失败", exc_info=True)
                    result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
                    await self._trace("delete_plan", args, result, started)
                    return result
        except Exception as exc:  # noqa: BLE001
            logger.warning("delete_plan 查询失败", exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("delete_plan", args, result, started)
            return result

        result = _ok(plan_id=plan_id, deleted=True)
        await self._trace("delete_plan", args, result, started)
        return result