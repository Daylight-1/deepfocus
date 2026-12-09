import asyncio
import contextlib
import json
from typing import AsyncIterable

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from fastapi.sse import EventSourceResponse
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import get_db
from deepfocus.deps import ensure_conversation_owner, get_current_user_id, prepare_chat
from deepfocus.schemas.conversation import (
    ConversationOut,
    ConversationUpdate,
    MessageCreate,
    MessageOut,
    QuizFollowupIn,
    ResumeIn,
)
from deepfocus.core.exceptions import SubjectNotFound
from deepfocus.repositories import subject_repo
from deepfocus.services import conversation_service

router=APIRouter()


def _map_sources(items: list[dict]) -> list[dict]:
    """把工具箱收集的 cited_chunks 映射成前端契约（chat 和 resume 共用）。"""
    return [
        {
            "chunk_id": c["chunk_id"],
            # ⭐ cite 必须带上：正文里的 [n] 靠它对应到这条资料。
            #    agent 模式下编号是工具按"本轮第几个命中"给的，不能靠数组下标猜
            #    （并发调工具时收集顺序会乱、展开块还会插在中间）。
            "cite": c.get("cite"),
            "source_name": c["source_name"],
            "heading": c["heading"],
            "score": round(c["score"], 2),
            "content": c["content"],
            # 回填块（同节补充）分数恒为 0，前端据此显示「同节补充」而不是 0.00
            "backfilled": bool(c.get("backfilled")),
        }
        for c in items
    ]

@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
async def get_conversation_messages(
    conversation_id: int,
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    messages = await conversation_service.list_messages(db, user_id,conversation_id)
    return messages

@router.post("/{conversation_id}/messages",response_class=EventSourceResponse)
async def chat(
    conversation_id: int,
    payload: MessageCreate,
    user_id: int = Depends(get_current_user_id),
    new_title: str | None = Depends(prepare_chat),
) -> AsyncIterable[dict]:
    if new_title:
        yield {"type": "title", "conversation_id": conversation_id, "title": new_title}
    full=""
    quiz_items: list = []
    interrupted = False
    skill_meta: str | None = None   # 本轮生效的技能（落进 assistant 的 meta，刷新后还能看到）
    # 必须在 try 之外先定义：没有召回时不会进 sources 分支，
    # 而 finally 里要用它 —— 定义在 try 内会 UnboundLocalError，把正常的流一起带崩
    sources_payload = None
    try:
        async for kind,data in conversation_service.chat_stream(
            conversation_id, user_id, payload.content, payload.skill
        ):
            if kind == "skill":
                # 技能生效（2026-12-08）：比正文更早到，前端据此在消息上标技能
                skill_meta = (data or {}).get("name")
                yield {"type": "skill", "conversation_id": conversation_id, **data}
                continue
            if kind == "sources":
                sources_payload = _map_sources(data)
                yield {"type": "sources", "items": sources_payload}
                continue
            elif kind == "thought":
                # 决策层每步的"为什么"（2026-11-27）：前端渲染成过程区，不进正文
                yield {
                    "type": "thought",
                    "conversation_id": conversation_id,
                    "text": data.get("text"),
                    "step": data.get("step"),
                }
                continue
            elif kind == "quiz":
                # AI 出题卡片：data 是题目列表，**不是正文**（拼进 full 会 TypeError）
                quiz_items.extend(data or [])
                yield {"type": "quiz", "conversation_id": conversation_id, "items": data}
                continue
            elif kind == "task":
                # 任务合同 / 执行步骤：前端渲染任务卡，不拼正文
                yield {
                    "type": "task",
                    "conversation_id": conversation_id,
                    "task": data.get("task") if isinstance(data, dict) else None,
                    "steps": data.get("steps") if isinstance(data, dict) else [],
                }
                continue
            elif kind == "stage":
                yield {"type":"stage","stage":"retrieval","message":"资料检索暂时不可用，本次直接由模型回答"}
                continue
            elif kind == "approval":
                yield {"type": "pending_approval", **data}
                continue
            elif kind == "error":
                msg = (data or {}).get("message") if isinstance(data, dict) else "本轮回答失败，请重试。"
                msg = msg or "本轮回答失败，请重试。"
                code = (data or {}).get("code") if isinstance(data, dict) else None
                interrupted = True
                if not full:
                    full = f"⚠️ {msg}"
                yield {
                    "type": "error", "conversation_id": conversation_id,
                    "message": msg, "code": code,
                }
                continue
            elif kind == "reasoning":
                # 2026-11-27 下线：生成模型不再产出 reasoning_content（见 agent/llm.py 注释）。
                # 保留这个分支只为兼容旧客户端 —— 正常不会再触发。
                continue
            if not isinstance(data, str):
                # 非正文事件（例如 quiz 的题目列表）不能拼进 full
                yield {"type": data.get("type") if isinstance(data, dict) else "quiz", "conversation_id": conversation_id}
                continue
            if not isinstance(data, str):
                continue
            full += data
            yield {"type": "delta", "conversation_id": conversation_id, "text": data}
        yield {"type": "end"}
    except asyncio.CancelledError:
        interrupted = True
        raise
    finally:
        # 只有卡片、没有正文时也要落库（否则卡片只在浏览器里，刷新即丢，reviewer #11）
        if full or quiz_items:
            meta: dict = {}
            if quiz_items:
                meta["quiz"] = quiz_items
            if skill_meta:
                meta["skill"] = skill_meta
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(
                    conversation_service.save_assistant_message(
                        conversation_id,
                        full,
                        interrupted,
                        sources_payload,
                        meta=meta,
                    )
                )

@router.get("/{conversation_id}/pending")
async def get_pending(
    conversation_id: int,
    user_id: int = Depends(get_current_user_id),
    conversation=Depends(ensure_conversation_owner),
):
    """这个会话有没有等着人点头的中断（刷新页面后靠它把确认卡捞回来）。"""
    return {"pending": await conversation_service.pending_approval(conversation_id)}


@router.post("/{conversation_id}/quiz-followup", response_class=EventSourceResponse)
async def quiz_followup(
    conversation_id: int,
    payload: QuizFollowupIn,
    conversation=Depends(ensure_conversation_owner),
    user_id: int = Depends(get_current_user_id),
) -> AsyncIterable[dict]:
    """用户答完一轮卡片 → 讲评（**不产生用户消息**）。

    和 `/messages` 一样用 `try/finally` 兜住：讲评比普通回答长，用户中途切走是常态，
    不兜就会"界面上看到讲了、库里一个字都没有"（reviewer #3）。
    """
    full = ""
    sources_payload = None
    quiz_items: list = []
    answered_meta: list = []
    question_ids = [a.question_id for a in payload.answers]
    answers = [a.model_dump(exclude_none=True) for a in payload.answers]
    # 幂等键：同一会话 + 同一批题 + 同一批作答 → 只讲评一次
    import hashlib

    raw_key = f"{conversation_id}|" + json.dumps(answers, sort_keys=True, ensure_ascii=False)
    idem = hashlib.sha1(raw_key.encode()).hexdigest()

    try:
        llm = await conversation_service._user_llm(user_id)
        answered_meta = await conversation_service.answer_meta(user_id, answers, llm=llm)
        async for kind, data in conversation_service.quiz_followup_stream(
            conversation_id, user_id, answers, answered=answered_meta
        ):
            if kind == "sources":
                sources_payload = _map_sources(data)
                yield {"type": "sources", "items": sources_payload}
                continue
            if kind == "thought":
                yield {
                    "type": "thought",
                    "conversation_id": conversation_id,
                    "text": data.get("text"),
                    "step": data.get("step"),
                }
                continue
            if kind == "quiz":
                quiz_items.extend(data or [])
                yield {"type": "quiz", "conversation_id": conversation_id, "items": data}
                continue
            if kind == "approval":
                yield {"type": "pending_approval", **data}
                continue
            if kind == "error":
                # 讲评整轮兜底（2026-12-09）：之前这里没有分支，服务层抛错 → SSE 静默断流，
                # 前端只会看到"正在讲解…"然后消失。
                msg = (data or {}).get("message") or "讲评失败，请重试。"
                code = (data or {}).get("code")
                if not full:
                    full = f"⚠️ {msg}"
                yield {
                    "type": "error", "conversation_id": conversation_id,
                    "message": msg, "code": code,
                }
                continue
            if not isinstance(data, str):
                continue
            full += data
            yield {"type": "delta", "conversation_id": conversation_id, "text": data}
    finally:
        # 先落库再 end：否则"end 已发、库还没写"的窗口里刷新就丢（reviewer #3）
        if full:
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(
                    conversation_service.append_assistant_message(
                        conversation_id,
                        full,
                        quiz_items=quiz_items,
                        answered=answered_meta,
                        question_ids=question_ids,
                        idempotency_key=idem,
                    )
                )

    yield {"type": "end"}


@router.post("/{conversation_id}/resume", response_class=EventSourceResponse)
async def resume(
    conversation_id: int,
    payload: ResumeIn,
    user_id: int = Depends(get_current_user_id),
    conversation=Depends(ensure_conversation_owner),
) -> AsyncIterable[dict]:
    """确认卡上的「确认 / 不要这版」→ 恢复中断，继续跑图（也是 SSE）。

    为什么是 SSE 而不是普通 JSON：确认之后模型还要说一句「已保存」/「那我按周三空着重排」，
    这段正文要流式推给前端，并且要落库。
    """
    full = ""
    sources_payload = None
    quiz_items: list = []
    errored = False
    skill_meta: str | None = None
    try:
        async for kind, data in conversation_service.resume_stream(
            conversation_id, user_id, payload.decision, payload.message or "", payload.days
        ):
            if kind == "skill":
                # 确认卡之后这一轮仍属于同一个技能（技能名在 checkpoint 的 state 里）
                skill_meta = (data or {}).get("name")
                yield {"type": "skill", "conversation_id": conversation_id, **data}
                continue
            if kind == "sources":
                sources_payload = _map_sources(data)
                yield {"type": "sources", "items": sources_payload}
                continue
            elif kind == "thought":
                # 同上（resume 通道）：确认卡之后的那一轮也要有过程区
                yield {
                    "type": "thought",
                    "conversation_id": conversation_id,
                    "text": data.get("text"),
                    "step": data.get("step"),
                }
                continue
            elif kind == "task":
                # 确认卡恢复后，验收完成/失败也要更新任务卡
                yield {
                    "type": "task",
                    "conversation_id": conversation_id,
                    "task": data.get("task") if isinstance(data, dict) else None,
                    "steps": data.get("steps") if isinstance(data, dict) else [],
                }
                continue
            elif kind == "quiz":
                # 确认后如果模型又出了题（例如"确认保存后顺手出两道"），卡片也要能落库
                quiz_items.extend(data or [])
                yield {"type": "quiz", "conversation_id": conversation_id, "items": data}
                continue
            elif kind == "approval":
                # reject 之后模型可能又排一版，再要一次确认
                yield {"type": "pending_approval", **data}
                continue
            elif kind == "error":
                errored = True
                msg = (data or {}).get("message") or "继续处理失败，请重试。"
                code = (data or {}).get("code")
                if not full:
                    full = f"⚠️ {msg}"
                yield {
                    "type": "error", "conversation_id": conversation_id,
                    "message": msg, "code": code,
                }
                continue
            elif kind == "reasoning":
                # 同上（resume 通道）：已下线，不再向前端推。
                continue
            if not isinstance(data, str):
                continue
            full += data
            yield {"type": "delta", "conversation_id": conversation_id, "text": data}
        yield {"type": "end"}
    finally:
        # 只有卡片、没有正文时也要落库（否则卡片只在浏览器里，刷新即丢，reviewer #11）
        if full or quiz_items:
            meta: dict = {}
            if quiz_items:
                meta["quiz"] = quiz_items
            if skill_meta:
                meta["skill"] = skill_meta
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(
                    conversation_service.save_assistant_message(
                        conversation_id, full, errored, sources_payload, meta=meta,
                    )
                )


@router.patch("/{conversation_id}", response_model=ConversationOut)
async def move_conversation(
    conversation_id: int,
    payload: ConversationUpdate,
    conversation=Depends(ensure_conversation_owner),
    db: AsyncSession = Depends(get_db),
    user_id: int = Depends(get_current_user_id),
):
    """把对话挪到另一个科目（`subject_id: null` = 未分类）。

    为什么要这个接口：建错科目后只能删了重建，对话历史会丢 —— 用户实际踩到过。
    """
    if payload.subject_id is not None:
        subject = await subject_repo.get_by_id(db, user_id, payload.subject_id)
        if subject is None or subject.space_id != conversation.space_id:
            raise SubjectNotFound(f"科目 {payload.subject_id} 不在这个空间里")
    await conversation_service.move_conversation(db, conversation, payload.subject_id)
    return conversation


@router.delete("/{conversation_id}",status_code=204)
async def delete_conversation(
    conversation_id: int,
    conversation=Depends(ensure_conversation_owner),
    db: AsyncSession = Depends(get_db),
):
    await conversation_service.delete_conversation(db,conversation)
    return None





