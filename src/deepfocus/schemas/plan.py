from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator, model_validator

MAX_PLAN_DAYS = 31          # 一个计划最多跨 31 天（"一个月"就是 30 天）
MAX_ITEMS_PER_DAY = 6
MAX_DAY_MINUTES = 480       # 单日 8 小时上限（防"今天学 12 小时"这种没法执行的安排）


class PlanItem(BaseModel):
    """计划里的一项：学什么、多久、怎么做、看哪篇笔记。"""

    subject: str = Field(..., min_length=1, max_length=50, description="科目名（取自用户的科目清单）")
    minutes: int = Field(..., ge=15, le=240, description="单项时长（分钟），15~240")
    detail: str = Field(
        default="",
        max_length=300,
        description="这一项具体学什么：章节 / 知识点，例如「B+ 树索引结构、回表与覆盖索引」",
    )
    steps: list[str] = Field(
        default_factory=list,
        max_length=4,
        description="具体动作 2~4 条，每条一句话，例如「读第 4 章 4.2」「做 3 道状态机题」",
    )
    refs: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="对应的笔记文件名（原样照抄 search_notes 返回的 source_name），前端可点开",
    )
    reason: str = Field(default="", max_length=160, description="为什么排这一项")

    @field_validator("steps", "refs")
    @classmethod
    def _each_line_short(cls, v: list[str]) -> list[str]:
        for line in v:
            if len(line) > 120:
                raise ValueError("steps / refs 的每条不超过 120 字")
        return v


class PlanDay(BaseModel):
    date: date
    dow: str = Field(default="", max_length=8, description="星期几，如「周一」；只用于展示")
    items: list[PlanItem] = Field(default_factory=list, max_length=MAX_ITEMS_PER_DAY)

    @field_validator("items")
    @classmethod
    def _daily_total(cls, items: list[PlanItem]) -> list[PlanItem]:
        total = sum(i.minutes for i in items)
        if total > MAX_DAY_MINUTES:
            raise ValueError(f"单日合计 {total} 分钟超过 8 小时上限，用户不会照着做")
        return items


class PlanRange(BaseModel):
    """计划的日期区间校验（按天，不按周）。

    规则：
      - 天数 1~31；
      - `days` 里的日期必须**严格递增**且落在 [start_date, start_date + 30] 内；
      - 允许中间空几天（休息日不排），但不允许乱序/超界。
    """

    start_date: date
    days: list[PlanDay] = Field(..., min_length=1, max_length=MAX_PLAN_DAYS)

    @model_validator(mode="after")
    def _check_range(self) -> "PlanRange":
        dates = [d.date for d in self.days]
        if dates != sorted(dates):
            raise ValueError("days 必须按日期升序")
        if len(set(dates)) != len(dates):
            raise ValueError("days 里有重复日期")
        span = (dates[-1] - self.start_date).days
        if span < 0 or span >= MAX_PLAN_DAYS:
            raise ValueError(f"日期超出一个计划的范围：start={self.start_date}，最后一天 {dates[-1]}")
        return self


class PlanCreate(PlanRange):
    """用户直接建计划（HTTP CRUD）。`start_date` 不必是周一 —— 计划按天算。"""

    note: str = Field(default="", max_length=120, description="汇总说明，如「总计 8.2 小时」")
    # 2026-11-30：补 space_id。不传 = 默认空间（旧行为）；传了必须属于当前用户。
    space_id: int | None = Field(default=None, description="计划所属空间；不传=默认空间")


class PlanUpdate(BaseModel):
    days: list[PlanDay] | None = Field(default=None, min_length=1, max_length=MAX_PLAN_DAYS)
    note: str | None = Field(default=None, max_length=120)


class PlanOut(BaseModel):
    plan_id: int
    week_start: date          # 列名历史原因：这里承载"计划起始日"（不一定是周一）
    days: list[PlanDay]
    note: str
    status: str
    created_at: datetime
    subject_id: int | None = None
    # 2026-11-30：补空间归属，前端不用再靠"请求时带了哪个 space_id"猜
    space_id: int | None = None

    @classmethod
    def from_model(cls, plan) -> "PlanOut":
        return cls(
            plan_id=plan.id,
            week_start=plan.week_start,
            days=plan.days,
            note=plan.note or "",
            status=plan.status,
            created_at=plan.created_at,
            subject_id=plan.subject_id,
            space_id=plan.space_id,
        )


class PlanCurrentOut(BaseModel):
    """`GET /plans/current` 的响应：没有生效计划时返回 `plan_id: null`，**不要 404**（API.md §2.4）。"""

    plan_id: int | None = None
    week_start: date | None = None
    days: list[PlanDay] | None = None
    note: str | None = None
    created_at: datetime | None = None
    subject_id: int | None = None
    space_id: int | None = None
