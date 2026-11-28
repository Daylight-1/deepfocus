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


async def overview(db: AsyncSession, user_id: int, space_id: int) -> list[dict]:
    """科目 + 每个科目下的条数（侧栏两级列表的数据源）。

    未分类（subject_id 为 NULL）单独一项，id=None，前端显示成「未分类」文件夹。
    """
    subjects = await list_subjects(db, user_id, space_id)
    counts = await subject_repo.count_items(db, user_id, space_id)

    rows = [
        {
            "id": s.id,
            "name": s.name,
            "conversations": counts["conversations"].get(s.id, 0),
            "documents": counts["documents"].get(s.id, 0),
            "plans": counts["plans"].get(s.id, 0),
            "questions": counts["questions"].get(s.id, 0),
        }
        for s in subjects
    ]
    rows.append(
        {
            "id": None,
            "name": "未分类",
            "conversations": counts["conversations"].get(None, 0),
            "documents": counts["documents"].get(None, 0),
            "plans": counts["plans"].get(None, 0),
            "questions": counts["questions"].get(None, 0),
        }
    )
    return rows
