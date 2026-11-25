"""统计类工具：打卡聚合 + 科目清单。

两个都只读，但用途不同：
    - `get_study_stats`：排计划的输入（投入趋势）
    - `list_spaces`：让模型知道"用户把学习分成哪几门"，生成计划时 subject 从这里选
"""

from __future__ import annotations

import logging
import time

from deepfocus.core.exceptions import DbUnavailable
from deepfocus.repositories import document_repo
from deepfocus.services import checkin_service, space_service
from deepfocus.services.agent.toolbox.base import (
    STATS_BY_DATE_DAYS,
    BaseTools,
    _degraded,
    _empty,
    _ok,
)

logger = logging.getLogger(__name__)


class StudyTools(BaseTools):
    """打卡与科目。"""

    async def get_study_stats(self, days: int = 28) -> dict:
        """打卡聚合：只返回汇总，不返回逐条记录。"""
        started = time.perf_counter()
        args = {"days": days}
        try:
            data = await checkin_service.get_checkins(self._db, self._user_id, days)
        except Exception as exc:  # noqa: BLE001
            logger.warning("get_study_stats 查询失败", exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("get_study_stats", args, result, started)
            return result

        summary = data.get("summary") or {}
        total_minutes = int(summary.get("total_minutes") or 0)

        if total_minutes == 0:
            result = _empty(
                days=days,
                total_minutes=0,
                days_active=0,
                streak=0,
                hint=f"用户最近 {days} 天没有打卡记录。不要编造他的学习情况。",
            )
        else:
            result = _ok(
                days=days,
                total_minutes=total_minutes,
                days_active=int(summary.get("days_active") or 0),
                streak=int(summary.get("streak") or 0),
                by_subject=[
                    {"subject": s["subject"], "minutes": int(s["minutes"])}
                    for s in (summary.get("by_subject") or [])
                ],
                by_date=[
                    {"date": str(row["date"]), "minutes": int(row["minutes"])}
                    for row in (summary.get("by_date") or [])[-STATS_BY_DATE_DAYS:]
                ],
            )

        await self._trace("get_study_stats", args, result, started)
        return result

    async def list_spaces(self) -> dict:
        """列科目 + 笔记总数。

        ⚠️ 没有"每个科目多少篇笔记"：文档不挂在空间上（`df_document` 只有 user_id + source_name），
        按文件名猜科目猜错比不给更糟。
        """
        started = time.perf_counter()
        try:
            spaces = await space_service.list_spaces(self._db, self._user_id)
            documents = await document_repo.list_by_user(self._db, self._user_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("list_spaces 查询失败", exc_info=True)
            result = _degraded(DbUnavailable(f"{type(exc).__name__}: {exc}"))
            await self._trace("list_spaces", {}, result, started)
            return result

        notes_total = len(documents)
        if not spaces:
            result = _empty(
                spaces=[],
                notes_total=notes_total,
                hint="用户还没建学习科目。生成计划时用打卡里出现过的 subject 就好。",
            )
        else:
            result = _ok(
                count=len(spaces),
                spaces=[{"space_id": s.id, "name": s.name} for s in spaces],
                notes_total=notes_total,
            )

        await self._trace("list_spaces", {}, result, started)
        return result