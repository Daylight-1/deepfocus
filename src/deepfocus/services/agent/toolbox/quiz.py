"""题库工具（给模型用的实现）：从当前科目的笔记出题。

⚠️ 本包不碰 agent/；`agent/tools/quiz.py` 只放 schema 合同。
"""

from __future__ import annotations

import time

from deepfocus.core.exceptions import DomainError, ToolArgsInvalid
from deepfocus.schemas.quiz_generation import MAX_QUESTIONS
from deepfocus.services.agent.toolbox.base import BaseTools, _denied, _degraded, _ok
from deepfocus.services.question_service import generate_questions


class QuizTools(BaseTools):
    """出题（写库）。"""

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
