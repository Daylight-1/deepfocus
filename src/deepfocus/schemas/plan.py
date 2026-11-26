from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator


class PlanItem(BaseModel):
    subject: str = Field(..., min_length=1, max_length=50, description="科目名（建议取自用户的科目清单）")
    minutes: int = Field(..., ge=15, le=240, description="单项时长（分钟），15~240")
    reason: str = Field(default="", max_length=120, description="为什么排这一项")
    detail: str = Field(
        default="",
        max_length=160,
        description="这一项具体学什么：章节 / 知识点，例如「B+ 树索引结构、回表与覆盖索引」",
    )


class PlanDay(BaseModel):
    date: date
    dow: str = Field(default="", max_length=8, description="星期几，如「周一」；只用于展示")
    items: list[PlanItem] = Field(default_factory=list)

    @field_validator("items")
    @classmethod
    def _daily_total(cls, items: list[PlanItem]) -> list[PlanItem]:
        total = sum(i.minutes for i in items)
        if total > 480:
            raise ValueError(f"单日合计 {total} 分钟超过 8 小时上限，用户不会照着做")
        return items


class PlanCreate(BaseModel):
    week_start: date = Field(..., description="计划起始周，必须是周一")
    days: list[PlanDay] = Field(..., min_length=1, max_length=7)
    note: str = Field(default="", max_length=120, description="汇总说明，如「总计 8.2 小时」")

    @field_validator("week_start")
    @classmethod
    def _must_be_monday(cls, v: date) -> date:
        if v.weekday() != 0:
            raise ValueError("week_start 必须是周一（weekday()==0）")
        return v


class PlanUpdate(BaseModel):
    days: list[PlanDay] | None = Field(default=None, min_length=1, max_length=7)
    note: str | None = Field(default=None, max_length=120)


class PlanOut(BaseModel):
    plan_id: int
    week_start: date
    days: list[PlanDay]
    note: str
    status: str
    created_at: datetime

    @classmethod
    def from_model(cls, plan) -> "PlanOut":
        return cls(
            plan_id=plan.id,
            week_start=plan.week_start,
            days=plan.days,
            note=plan.note or "",
            status=plan.status,
            created_at=plan.created_at,
        )


class PlanCurrentOut(BaseModel):
    """`GET /plans/current` 的响应：没有生效计划时返回 `plan_id: null`，**不要 404**（API.md §2.4）。"""

    plan_id: int | None = None
    week_start: date | None = None
    days: list[PlanDay] | None = None
    note: str | None = None
    created_at: datetime | None = None