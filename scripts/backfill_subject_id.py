"""一次性回填：按资料路径第一段猜科目，建科目并挂上 subject_id。

2026-11-28 引入「科目 = 主组织维度」。历史数据没有 subject_id，
但资料路径自带线索（`LangGraph/知识章节/19_….md` → 科目 `LangGraph`）。
对话没有可靠线索 → 留空（未分类）。

用法：python scripts/backfill_subject_id.py [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import select  # noqa: E402

from deepfocus.core.db import SessionLocal  # noqa: E402
from deepfocus.models.document import Document  # noqa: E402
from deepfocus.models.plan import StudyPlan  # noqa: E402
from deepfocus.models.subject import Subject  # noqa: E402


def _guess(source_name: str) -> str | None:
    """路径第一段就是科目名；文件直接在根目录（无 /）→ 猜不出，返回 None。"""
    name = (source_name or "").strip()
    if "/" not in name:
        return None
    seg = name.split("/", 1)[0].strip()
    return seg[:30] if seg else None


async def _ensure(db, user_id: int, space_id: int, name: str, dry_run: bool):
    subject = await db.scalar(
        select(Subject).where(
            Subject.user_id == user_id,
            Subject.space_id == space_id,
            Subject.name == name,
        )
    )
    if subject is not None:
        return subject, False
    if dry_run:
        return None, True
    subject = Subject(user_id=user_id, space_id=space_id, name=name)
    db.add(subject)
    await db.flush()
    return subject, True


async def main(dry_run: bool) -> None:
    async with SessionLocal() as db:
        docs = (await db.execute(select(Document).where(Document.subject_id.is_(None)))).scalars().all()
        print(f"待处理资料: {len(docs)}")

        made = assigned = 0
        for doc in docs:
            name = _guess(doc.source_name)
            if not name:
                continue
            subject, created = await _ensure(db, doc.user_id, doc.space_id, name, dry_run)
            if created:
                made += 1
                if dry_run:
                    print(f"  [dry] 将创建科目「{name}」（space {doc.space_id}）")
                    continue
            if not dry_run and subject is not None:
                doc.subject_id = subject.id
                assigned += 1

        # 计划：所有条目的科目名一致时才挂（否则是混合科目，留未分类）
        plans = (await db.execute(select(StudyPlan).where(StudyPlan.subject_id.is_(None)))).scalars().all()
        plan_assigned = 0
        for plan in plans:
            names = {
                (item.get("subject") or "").strip()
                for day in (plan.days or [])
                for item in (day.get("items") or [])
                if (item.get("subject") or "").strip()
            }
            if len(names) != 1:
                continue
            name = next(iter(names))[:30]
            subject, created = await _ensure(db, plan.user_id, plan.space_id, name, dry_run)
            if created:
                made += 1
            if not dry_run and subject is not None:
                plan.subject_id = subject.id
                plan_assigned += 1

        if dry_run:
            await db.rollback()
            print("dry-run：未写入")
        else:
            await db.commit()
            print(f"新建科目 {made} 个；资料挂上 {assigned} 篇；计划挂上 {plan_assigned} 份")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.dry_run))