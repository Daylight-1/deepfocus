from datetime import date as Date
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CheckinCreate(BaseModel):
    date:Date=Field()
    subject:str=Field(min_length=1,max_length=50)
    duration_minutes:int=Field(ge=1,le=1440,description="时长（分钟）")
    mood:Literal["great","good","normal","tired"]|None=Field(default=None,description="心情")
    note:str|None=Field(default=None,max_length=200,description="备注")
    space_id:int|None=Field(default=None,description="所属空间；不传=默认空间")
    subject_id:int|None=Field(default=None,description="所属科目 id；不传则按 subject 名字找")

    @field_validator("date")
    @classmethod
    def not_future(cls, v: Date) -> Date:
        if v > Date.today():
            raise ValueError("打卡日期不能是未来")
        return v

class CheckinOut(BaseModel):
    id:int
    date:Date
    subject:str
    duration_minutes:int
    mood:Literal["great","good","normal","tired"]|None
    note:str|None
    created_at:datetime
    subject_id:int|None = None
    model_config = ConfigDict(from_attributes=True)

class SubjectMinutes(BaseModel):
    subject: str
    subject_id: int | None = None
    minutes: int

class DateMinutes(BaseModel):
    date: Date
    minutes: int

class CheckinSummary(BaseModel):
    total_minutes: int
    days_active: int
    streak: int
    by_subject: list[SubjectMinutes]
    by_date: list[DateMinutes]

class CheckinListOut(BaseModel):
    records: list[CheckinOut]
    summary: CheckinSummary

