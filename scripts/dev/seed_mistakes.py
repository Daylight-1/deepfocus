"""一次性：给验收账号造几条错题（不进 git）。

为什么用脚本而不是 psql：Windows 终端里 psql -c 带中文会按本地码页写坏，
SQLAlchemy 走 UTF-8，稳定。
"""

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete

from deepfocus.core.db import SessionLocal
from deepfocus.models.question import Mistake, Question

UID, SPACE, SUBJECT = 5, 40, 37

SEED = [
    ("B+ 树为什么适合范围查询？", ["B+树"], 0, 4, None),            # 弱：掌握度 0、错 4 次、已到期
    ("B+ 树和 B 树的区别是什么？", ["B+树"], 1, 2, 2),             # 中
    ("事务的隔离级别有哪几种？", ["事务"], 0, 3, 0),                # 今天到期
    ("MVCC 解决了什么问题？", ["事务"], 2, 1, 6),                  # 已掌握大半
    ("索引回表是什么？", ["索引"], 1, 2, 1),
]


async def main() -> None:
    now = datetime.now(timezone.utc)
    async with SessionLocal() as db:
        # 幂等：先清掉这账号的旧验收数据（只动 uid=5 的自造题）
        await db.execute(delete(Mistake).where(Mistake.user_id == UID))
        await db.execute(delete(Question).where(Question.user_id == UID))

        for stem, tags, mastery, wrong, due_days in SEED:
            q = Question(
                user_id=UID, space_id=SPACE, subject_id=SUBJECT,
                question_type="single", stem=stem,
                options=["选项甲", "选项乙", "选项丙", "选项丁"],
                answer_index=0, answer={"index": 0},
                knowledge_tags=tags, explanation="验收用示例题", difficulty="normal",
            )
            db.add(q)
            await db.flush()
            db.add(
                Mistake(
                    user_id=UID, space_id=SPACE, subject_id=SUBJECT,
                    question_id=q.id, wrong_answer="选项乙",
                    wrong_count=wrong, mastery=mastery,
                    last_reviewed_at=now - timedelta(days=2),
                    next_review_at=None if due_days is None else now + timedelta(days=due_days),
                    created_at=now - timedelta(days=7),
                )
            )
        await db.commit()
    print("seeded", len(SEED), "mistakes for user", UID)


if __name__ == "__main__":
    asyncio.run(main())