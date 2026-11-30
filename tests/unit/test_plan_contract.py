"""计划契约：按天（start_date 不必周一）、space_id 归属、PATCH 日期校验。

这三个点都是 2026-11-30 补的：
  - 前端原来发 `week_start`，后端 `PlanCreate` 只认 `start_date` → 手动新建直接 422；
  - `PlanCreate` 没有 `space_id` → 计划只能落默认空间；
  - `PATCH` 只校验单日/单项，日期升序/范围没人管 → 能改出超界日期。
"""

from datetime import date, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from deepfocus.core.exceptions import ToolArgsInvalid
from deepfocus.schemas.plan import PlanCreate, PlanOut
from deepfocus.services.plan_service import _check_days


def _day(d: str, items: list | None = None) -> dict:
    return {"date": d, "dow": "周一", "items": items or []}


def test_plan_create_accepts_any_weekday_and_space():
    """按天算：12-02 是周三，也合法；space_id 能透传。"""
    payload = PlanCreate(start_date="2026-12-02", space_id=7, days=[_day("2026-12-02")])
    assert payload.start_date == date(2026, 12, 2)
    assert payload.space_id == 7


def test_plan_create_requires_start_date():
    with pytest.raises(ValidationError):
        PlanCreate(space_id=7, days=[_day("2026-12-02")])


def test_plan_out_exposes_space_id():
    model = SimpleNamespace(
        id=1,
        week_start=date(2026, 12, 2),
        days=[_day("2026-12-02")],
        note="",
        status="approved",
        created_at=datetime(2026, 11, 30, 19, 0),
        subject_id=None,
        space_id=7,
    )
    assert PlanOut.from_model(model).space_id == 7


def test_check_days_accepts_valid_range():
    _check_days(date(2026, 12, 2), [_day("2026-12-02"), _day("2026-12-05")])


@pytest.mark.parametrize(
    "days,why",
    [
        ([_day("2026-12-05"), _day("2026-12-02")], "倒序"),
        ([_day("2026-12-02"), _day("2026-12-02")], "重复"),
        ([_day("2026-12-01")], "早于起始日"),
        ([_day("2027-01-05")], "超过 31 天"),
        ([], "空"),
    ],
)
def test_check_days_rejects_bad_ranges(days, why):
    with pytest.raises(ToolArgsInvalid):
        _check_days(date(2026, 12, 2), days)
