"""题库接口（2026-11-28）：AI 出题 → 作答判分 → 错题本。

三组路由：
  POST /spaces/{space_id}/questions/generate   让 AI 从该科目笔记出一批题
  GET  /questions?space_id&subject_id          看已有题目
  POST /questions/{id}/answer                  作答（答错自动进错题本）
  GET  /mistakes?space_id&subject_id&mastery_max   错题本
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import get_db
from deepfocus.core.exceptions import ToolArgsInvalid
from deepfocus.deps import get_current_user_id
from deepfocus.services import question_service

router = APIRouter()


class GenerateIn(BaseModel):
    subject_id: int | None = Field(default=None, description="按科目出题；不传=整个空间")
    count: int = Field(default=5, ge=1, le=10, description="出几道（1~10）")


class AnswerIn(BaseModel):
    choice: int = Field(ge=0, le=3, description="你选的选项下标（0~3）")


class QuestionOut(BaseModel):
    id: int
    subject_id: int | None = None
    stem: str
    options: list[str]
    answer_index: int
    explanation: str = ""
    source_heading: str = ""


class AnswerOut(BaseModel):
    correct: bool
    answer_index: int
    explanation: str
    mastery: int | None = None


@router.post("/spaces/{space_id}/questions/generate", response_model=list[QuestionOut])
async def generate(
    space_id: int,
    payload: GenerateIn,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """AI 从该科目（或整个空间）的笔记片段出题。

    ⚠️ 出题质量取决于资料量：只有几段时题目会很相近 —— 前端应提示"先传资料"。
    """
    # 和聊天一致：用户配了自己的 Key 就用他的模型（BYOK），否则回落服务端默认
    from deepfocus.services import conversation_service

    llm = await conversation_service._user_llm(user_id)
    try:
        rows = await question_service.generate_questions(
            db, user_id, space_id, subject_id=payload.subject_id, count=payload.count, llm=llm
        )
    except ValueError as exc:
        raise ToolArgsInvalid(str(exc)) from exc
    return [
        QuestionOut(
            id=q.id, subject_id=q.subject_id, stem=q.stem, options=q.options,
            answer_index=q.answer_index, explanation=q.explanation or "",
            source_heading=q.source_heading or "",
        )
        for q in rows
    ]


@router.get("/questions", response_model=list[QuestionOut])
async def list_questions(
    space_id: int | None = Query(None),
    subject_id: int | None = Query(None),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    rows = await question_service.list_questions(
        db, user_id, space_id=space_id, subject_id=subject_id, limit=limit
    )
    return [
        QuestionOut(
            id=q.id, subject_id=q.subject_id, stem=q.stem, options=q.options,
            answer_index=q.answer_index, explanation=q.explanation or "",
            source_heading=q.source_heading or "",
        )
        for q in rows
    ]


@router.post("/questions/{question_id}/answer", response_model=AnswerOut)
async def answer(
    question_id: int,
    payload: AnswerIn,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """作答。答错自动进错题本（掌握度 0），答对且之前在错题本里则掌握度 +1。"""
    try:
        result = await question_service.answer_question(db, user_id, question_id, payload.choice)
    except ValueError as exc:
        raise ToolArgsInvalid(str(exc)) from exc
    return AnswerOut(**result)


@router.delete("/questions/{question_id}", status_code=204)
async def delete_question(
    question_id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """删一道题（连带它的错题记录，外键级联）。"""
    try:
        await question_service.delete_question(db, user_id, question_id)
    except ValueError as exc:
        raise ToolArgsInvalid(str(exc)) from exc
    return None


@router.get("/mistakes")
async def list_mistakes(
    space_id: int | None = Query(None),
    subject_id: int | None = Query(None),
    mastery_max: int | None = Query(None, ge=0, le=3, description="只看掌握度 ≤ 这个值的"),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    return await question_service.list_mistakes(
        db, user_id, space_id=space_id, subject_id=subject_id,
        mastery_max=mastery_max, limit=limit,
    )


@router.get("/mistakes/due")
async def list_due(
    space_id: int | None = Query(None),
    subject_id: int | None = Query(None),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """今天该复习的错题（间隔复习到点的）。"""
    return await question_service.list_due(
        db, user_id, space_id=space_id, subject_id=subject_id, limit=limit
    )


@router.delete("/mistakes/{mistake_id}", status_code=204)
async def delete_mistake(
    mistake_id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """删一条错题记录（题目保留在题库里）。"""
    try:
        await question_service.delete_mistake(db, user_id, mistake_id)
    except ValueError as exc:
        raise ToolArgsInvalid(str(exc)) from exc
    return None
