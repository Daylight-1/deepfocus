from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.study_record import StudyRecord


async def create(db:AsyncSession,user_id,date,subject,duration_minutes,mood,note):
    """创建打卡记录"""
    study_record = StudyRecord(
        user_id=user_id,
        date=date,
        subject=subject,
        duration_minutes=duration_minutes,
        mood=mood,
        note=note,
    )
    db.add(study_record)
    await db.flush()
    await db.refresh(study_record)
    return study_record

async def list_by_range(db:AsyncSession,user_id,start_date):
    """获取打卡记录"""
    stmt=select(StudyRecord).where(StudyRecord.user_id==user_id,StudyRecord.date>=start_date).order_by(StudyRecord.date.desc())
    result = await db.execute(stmt)
    return result.scalars().all()
