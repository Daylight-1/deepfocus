from datetime import date as Date
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.repositories import checkin_repo
from deepfocus.services.space_service import ensure_default_space


async def create_checkin(
    db: AsyncSession,
    user_id,
    date,
    subject,
    duration_minutes,
    mood,
    note,
    space_id: int | None = None,
    subject_id: int | None = None,
):
    if space_id is None:
        space_id = (await ensure_default_space(db, user_id)).id

    # 2026-11-28：科目升为主组织维度。优先用显式 subject_id；
    # 没传就按名字在空间里找（找不到就留空 —— 打卡是历史数据，不该因为没建科目而失败）
    if subject_id is None:
        from deepfocus.repositories import subject_repo

        found = await subject_repo.get_by_name(db, user_id, space_id, (subject or "").strip()[:30])
        subject_id = found.id if found is not None else None
    checkin = await checkin_repo.create(
        db,
        user_id=user_id,
        space_id=space_id,
        date=date,
        subject=subject,
        duration_minutes=duration_minutes,
        mood=mood,
        note=note,
        subject_id=subject_id,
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

    # ② 按科目聚合（2026-11-28 改：以 subject_id 为准，字符串只做兜底）
    #
    # 为什么不再按字符串：科目改名后，历史打卡里的旧字符串还在，会分裂成两行；
    # 现在优先用 `subject_id`，老数据（id 为空）按名字回查一次，查不到才落「未分类」。
    # 输出同时带 `subject_id`，前端可以直接点进科目。
    from deepfocus.repositories import subject_repo

    subjects = await subject_repo.list_by_space(db, user_id, space_id) if space_id else []
    name_to_id = {s.name: s.id for s in subjects}
    id_to_name = {s.id: s.name for s in subjects}

    subject_sum: dict[int | None, int] = {}
    fallback_name: dict[int | None, str] = {}
    for r in checkin_list:
        sid = r.subject_id
        if sid is None:
            sid = name_to_id.get((r.subject or "").strip())
        subject_sum[sid] = subject_sum.get(sid, 0) + r.duration_minutes
        if sid is not None:
            fallback_name[sid] = id_to_name.get(sid, r.subject)
        else:
            fallback_name[None] = "未分类"

    by_subject = [
        {
            "subject": fallback_name.get(sid) or "未分类",
            "subject_id": sid,
            "minutes": minutes,
        }
        for sid, minutes in sorted(subject_sum.items(), key=lambda kv: kv[1], reverse=True)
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
