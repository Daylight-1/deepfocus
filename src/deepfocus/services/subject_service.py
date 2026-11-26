"""科目（空间内分类）的业务层。

规则：
  - 同一空间内同名科目只保留一条（重复创建直接返回已有的，幂等）；
  - 名字去空白、最长 30 字；
  - 删除是硬删（科目本身没历史价值，打卡里的 subject 是文本快照，不跟着变）。
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.exceptions import SubjectNotFound
from deepfocus.models.subject import Subject
from deepfocus.repositories import subject_repo


def _normalize(name: str) -> str:
    text = " ".join((name or "").split())
    if not text:
        raise ValueError("科目名不能为空")
    return text[:30]


async def list_subjects(db: AsyncSession, user_id: int, space_id: int) -> list[Subject]:
    return list(await subject_repo.list_by_space(db, user_id, space_id))


async def create_subject(db: AsyncSession, user_id: int, space_id: int, name: str) -> Subject:
    text = _normalize(name)
    existed = await subject_repo.get_by_name(db, user_id, space_id, text)
    if existed is not None:
        return existed
    subject = await subject_repo.create(db, user_id, space_id, text)
    await db.commit()
    return subject


async def delete_subject(db: AsyncSession, user_id: int, subject_id: int) -> None:
    rows = await subject_repo.remove(db, user_id, subject_id)
    if not rows:
        raise SubjectNotFound(f"科目 {subject_id} 不存在")
    await db.commit()