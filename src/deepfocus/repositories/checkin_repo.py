from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.study_record import StudyRecord


async def create(
    db: AsyncSession, user_id, space_id, date, subject, duration_minutes, mood, note,
    subject_id: int | None = None,
):
    """创建打卡记录（`subject` 字符串保留给历史数据，`subject_id` 是新的主关联）。"""
    study_record = StudyRecord(
        user_id=user_id,
        space_id=space_id,
        date=date,
        subject=subject,
        duration_minutes=duration_minutes,
        mood=mood,
        note=note,
        subject_id=subject_id,
    )
    db.add(study_record)
    await db.flush()
    await db.refresh(study_record)
    return study_record

async def list_by_range(db:AsyncSession,user_id,start_date,space_id=None):
    """获取打卡记录；space_id 给了就只取该空间（记忆边界：统计按空间隔离）。"""
    stmt=select(StudyRecord).where(StudyRecord.user_id==user_id,StudyRecord.date>=start_date)
    if space_id is not None:
        stmt=stmt.where(StudyRecord.space_id==space_id)
    stmt=stmt.order_by(StudyRecord.date.desc())
    result = await db.execute(stmt)
    return result.scalars().all()
