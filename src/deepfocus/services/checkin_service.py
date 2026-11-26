from datetime import date as Date
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.repositories import checkin_repo
from deepfocus.services.space_service import ensure_default_space


async def create_checkin(
    db: AsyncSession, user_id, date, subject, duration_minutes, mood, note, space_id: int | None = None
):
    if space_id is None:
        space_id = (await ensure_default_space(db, user_id)).id
    checkin = await checkin_repo.create(
        db,
        user_id=user_id,
        space_id=space_id,
        date=date,
        subject=subject,
        duration_minutes=duration_minutes,
        mood=mood,
        note=note,
    )
    await db.commit()
    return checkin


async def get_checkins(db: AsyncSession, user_id, days, space_id: int | None = None):
    today = Date.today()
    start = today - timedelta(days=days - 1)
    checkin_list = await checkin_repo.list_by_range(db, user_id, start, space_id=space_id)

    # ① 总时长 / 活跃天数
    total = sum(r.duration_minutes for r in checkin_list)
    days_active = len({r.date for r in checkin_list})

    # ② 按科目聚合：{科目: 分钟} → 列表（按分钟降序）
    subject_sum: dict[str, int] = {}
    for r in checkin_list:
        subject_sum[r.subject] = subject_sum.get(r.subject, 0) + r.duration_minutes
    by_subject = [
        {"subject": subject, "minutes": minutes}
        for subject, minutes in sorted(subject_sum.items(), key=lambda kv: kv[1], reverse=True)
    ]

    # ③ 按日期聚合：{日期: 分钟}，并把没有记录的日子补 0
    day_sum: dict[Date, int] = {}
    for r in checkin_list:
        day_sum[r.date] = day_sum.get(r.date, 0) + r.duration_minutes

    by_date = []
    cursor = start
    while cursor <= today:
        by_date.append({"date": cursor, "minutes": day_sum.get(cursor, 0)})
        cursor += timedelta(days=1)

    # ④ streak：今天没记录就从昨天算起，往前数到第一个空白天
    day = today if day_sum.get(today, 0) > 0 else today - timedelta(days=1)
    streak = 0
    while day_sum.get(day, 0) > 0:
        streak += 1
        day -= timedelta(days=1)

    return {
        "records": checkin_list,
        "summary": {
            "total_minutes": total,
            "days_active": days_active,
            "streak": streak,
            "by_subject": by_subject,
            "by_date": by_date,
        },
    }
