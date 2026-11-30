"""题库的数据访问层（df_question）。

分层规则（ARCH §2）：**单表读写在这里，业务判断/事务在 service。**
2026-11-30：把 `question_service.py` 里的 `select` / 裸 SQL 搬到这里。
"""

from collections.abc import Sequence

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.question import Question


async def get_by_id(db: AsyncSession, user_id: int, question_id: int) -> Question | None:
    """按 id 取题。⚠️ 必须带 user_id，否则是跨租户读。"""
    return await db.scalar(
        select(Question).where(Question.id == question_id, Question.user_id == user_id)
    )


async def list_by_user(
    db: AsyncSession,
    user_id: int,
    space_id: int | None = None,
    subject_id: int | None = None,
    limit: int = 50,
    question_type: str | None = None,
    tag: str | None = None,
) -> Sequence[Question]:
    stmt = select(Question).where(Question.user_id == user_id)
    if space_id is not None:
        stmt = stmt.where(Question.space_id == space_id)
    if subject_id is not None:
        stmt = stmt.where(Question.subject_id == subject_id)
    if question_type:
        stmt = stmt.where(Question.question_type == question_type)
    if tag:
        # JSONB 数组包含：`knowledge_tags @> '["B+树"]'`（走 GIN）
        stmt = stmt.where(Question.knowledge_tags.contains([tag]))
    stmt = stmt.order_by(Question.id.desc()).limit(limit)
    return (await db.execute(stmt)).scalars().all()


async def create_many(db: AsyncSession, rows: list[dict]) -> list[Question]:
    """批量建题并 flush，不 commit（事务归 service）。"""
    items = [Question(**row) for row in rows]
    db.add_all(items)
    await db.flush()
    return items


async def delete(db: AsyncSession, question: Question) -> None:
    await db.delete(question)
    await db.flush()


async def aggregate_tags(
    db: AsyncSession,
    user_id: int,
    space_id: int | None = None,
    subject_id: int | None = None,
    limit: int = 50,
) -> list[dict]:
    """标签 + 题数；只读聚合，不返回 ORM 对象。

    为什么用 SQL：要 `jsonb_array_elements_text()` 把 JSONB 数组展开成行再 GROUP BY；
    用 ORM 的 `table_valued()` 也能写，但这里是一段只读聚合，SQL 更直观。
    参数全部绑定，不拼字符串。
    """
    where = ["q.user_id = :uid"]
    params: dict = {"uid": user_id, "lim": max(1, min(int(limit), 100))}
    if space_id is not None:
        where.append("q.space_id = :sid")
        params["sid"] = space_id
    if subject_id is not None:
        where.append("q.subject_id = :subj")
        params["subj"] = subject_id
    sql = text(
        f"""
        select t.tag as tag, count(*) as n
        from df_question q,
             jsonb_array_elements_text(q.knowledge_tags) as t(tag)
        where {" and ".join(where)}
        group by t.tag
        order by n desc, t.tag
        limit :lim
        """
    )
    rows = (await db.execute(sql, params)).mappings().all()
    return [{"tag": r["tag"], "count": r["n"]} for r in rows]