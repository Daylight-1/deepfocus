"""题库工具（给模型用的实现）：从当前科目的笔记出题 + 错题重练聚类。

⚠️ 本包不碰 agent/；`agent/tools/quiz.py` 只放 schema 合同。
"""

from __future__ import annotations

import time
from datetime import datetime

from deepfocus.core.exceptions import DomainError, ToolArgsInvalid
from deepfocus.repositories import mistake_repo
from deepfocus.schemas.quiz_generation import MAX_QUESTIONS
from deepfocus.services.agent.toolbox.base import BaseTools, _denied, _degraded, _ok
from deepfocus.services.question_service import generate_questions

# ---- 错题聚类（2026-12-08）：纯函数，不碰 DB，便于单测 ----
UNTAGGED = "未标注"
CLUSTER_ITEMS_MAX = 8          # 每个簇最多列几道题（再多对模型没用，还会顶掉预算）
STEM_PREVIEW_CHARS = 60


def _priority(avg_mastery: float, wrong_total: int, due_ratio: float) -> float:
    """重练优先级（0~4.5）。

    三项相加，系数是产品判断不是数学推导：
      - 掌握度：0~3，权重 2.0 —— "会不会"是最直接的信号；
      - 错误次数：封顶 5 次，权重 1.0 —— 错 5 次和错 10 次对用户是同一件事；
      - 到期比例：0~1，权重 1.5 —— 间隔复习到点的题，今天不练明天就忘。
    结果只用来排序，不给用户看数字（避免"为什么是 3.17"这类追问）。
    """
    return round(
        2.0 * (3.0 - avg_mastery) / 3.0
        + 1.0 * min(wrong_total, 5) / 5.0
        + 1.5 * due_ratio,
        2,
    )


def cluster_mistakes(rows, now: datetime, *, limit: int = 20) -> dict:
    """把 (Mistake, Question) 列表按知识点聚成簇，并给出重练顺序。

    ⚠️ 每题只归入**第一个** `knowledge_tags`，无标签进「未标注」——
    这样各簇 `count` 相加 = 总题数，用户看到的分组是可信的。
    （多标签的信息不丢：放在 `items[].more_tags` 里，供模型展开讲。）
    """
    buckets: dict[str, list] = {}
    for mistake, question in rows[:limit]:
        tags = list(getattr(question, "knowledge_tags", None) or [])
        primary = str(tags[0]).strip() if tags else UNTAGGED
        buckets.setdefault(primary or UNTAGGED, []).append((mistake, question, tags))

    clusters = []
    for tag, items in buckets.items():
        mastery = [int(m.mastery or 0) for m, _, _ in items]
        wrong = [int(m.wrong_count or 0) for m, _, _ in items]
        due = [
            m for m, _, _ in items
            if getattr(m, "next_review_at", None) is None or m.next_review_at <= now
        ]
        avg_mastery = sum(mastery) / len(mastery)
        due_ratio = len(due) / len(items)
        clusters.append(
            {
                "tag": tag,
                "count": len(items),
                "avg_mastery": round(avg_mastery, 2),
                "wrong_total": sum(wrong),
                "due": len(due),
                "priority": _priority(avg_mastery, sum(wrong), due_ratio),
                "items": [
                    {
                        "question_id": q.id,
                        "stem": (q.stem or "")[:STEM_PREVIEW_CHARS],
                        "question_type": getattr(q, "question_type", None) or "single",
                        "mastery": int(m.mastery or 0),
                        "wrong_count": int(m.wrong_count or 0),
                        "next_review_at": (
                            m.next_review_at.isoformat() if getattr(m, "next_review_at", None) else None
                        ),
                        "more_tags": [str(t) for t in tags[1:]],
                    }
                    for m, q, tags in items[:CLUSTER_ITEMS_MAX]
                ],
            }
        )

    clusters.sort(key=lambda c: (-c["priority"], -c["count"], c["tag"]))
    return {
        "total": sum(c["count"] for c in clusters),
        "clusters": clusters,
        "order": [
            {
                "tag": c["tag"],
                "why": (
                    f"错 {c['wrong_total']} 次、"
                    f"平均掌握度 {c['avg_mastery']}/3、"
                    f"{c['due']} 题到期"
                ),
            }
            for c in clusters
        ],
    }


class QuizTools(BaseTools):
    """出题（写库）+ 错题重练（只读）。"""

    async def review_mistakes(
        self, subject: str = "", limit: int = 20, only_due: bool = False
    ) -> dict:
        """按知识点聚类错题，给出重练顺序（只读，不写库）。"""
        started = time.perf_counter()
        limit = max(1, min(int(limit), 50))
        args = {"subject": subject, "limit": limit, "only_due": bool(only_due), "space_id": self._space_id}
        if not self._space_id:
            result = _denied(ToolArgsInvalid("没有空间上下文，读不了错题"))
            await self._trace("review_mistakes", args, result, started)
            return result

        try:
            resolved = await self.resolve_subject(subject)
            now = datetime.now().astimezone()
            async with self._session() as db:
                if only_due:
                    rows = await mistake_repo.list_due_with_questions(
                        db, self._user_id, now,
                        space_id=self._space_id, subject_id=resolved["id"], limit=limit,
                    )
                else:
                    rows = await mistake_repo.list_with_questions(
                        db, self._user_id,
                        space_id=self._space_id, subject_id=resolved["id"], limit=limit,
                    )
        except DomainError as exc:
            result = _denied(ToolArgsInvalid(str(exc)))
            await self._trace("review_mistakes", args, result, started)
            return result
        except Exception as exc:  # noqa: BLE001
            result = _degraded(ToolArgsInvalid(f"{type(exc).__name__}: {exc}"))
            await self._trace("review_mistakes", args, result, started)
            return result

        if not rows:
            result = {
                "status": "empty",
                "subject": resolved.get("name"),
                "hint": (
                    "还没有错题记录（或者今天没有到期的）。先让用户做几道题，"
                    "答错的会自动进错题本；别把「没记录」说成「你学得没问题」。"
                ),
            }
            await self._trace("review_mistakes", args, result, started)
            return result

        clustered = cluster_mistakes(rows, now, limit=limit)
        result = _ok(
            subject=resolved.get("name"),
            only_due=bool(only_due),
            **clustered,
            hint=(
                "按 order 的顺序讲：先说哪个知识点最该先练（一句依据），"
                "再逐个说这一簇错了几次、该做什么；**不要逐题复述题干**。"
                "用户要排进计划时，用 save_plan 把重练项写进 day.items。"
            ),
        )
        await self._trace("review_mistakes", args, result, started)
        return result

    async def create_questions(
        self, count: int = 5, topic: str = "", types: list[str] | None = None,
        memory_block: str = "",
    ) -> dict:
        """按当前科目出 N 道题（单选/多选/判断），落库并返回题目（**不含答案**）。"""
        started = time.perf_counter()
        count = max(1, min(int(count), MAX_QUESTIONS))
        types = list(types or ["single"])
        args = {"count": count, "topic": topic, "types": types, "subject_id": self._subject_id}
        denied = await self._deny_if_read_only("create_questions", args, started)
        if denied:
            return denied

        if not self._space_id:
            result = _denied(ToolArgsInvalid("没有空间上下文，出不了题"))
            await self._trace("create_questions", args, result, started)
            return result

        try:
            async with self._session() as db:
                rows = await generate_questions(
                    db,
                    self._user_id,
                    self._space_id,
                    subject_id=self._subject_id,
                    count=count,
                    topic=topic,
                    types=types,
                    llm=self._llm,
                    memory_block=memory_block,
                )
        except DomainError as exc:  # 资料不足 / 题目不存在：重试无意义
            result = _denied(ToolArgsInvalid(str(exc)))
            await self._trace("create_questions", args, result, started)
            return result
        except Exception as exc:  # noqa: BLE001
            result = _degraded(ToolArgsInvalid(f"{type(exc).__name__}: {exc}"))
            await self._trace("create_questions", args, result, started)
            return result

        # ⚠️ 不返回 answer_index / explanation：题目要用户先做，答案不能跟着事件走
        items = [
            {
                "id": q.id,
                "stem": q.stem,
                "options": list(q.options),
                "question_type": q.question_type or "single",
                "tags": list(q.knowledge_tags or []),
                # 填空题：只告诉前端有几个空，**不告诉答案**
                "blank_count": len((q.answer or {}).get("blanks") or []),
            }
            for q in rows
        ]
        result = _ok(
            count=len(items),
            topic=topic,
            items=items,
            hint=(
                "题目已出好并存进题库。请用一两句话说明出了几道、考什么范围，"
                "然后让用户直接在卡片上作答；**不要复述题干和选项**。"
            ),
        )
        await self._trace("create_questions", args, result, started)
        return result
