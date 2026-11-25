import asyncio
import contextlib
from typing import AsyncIterable

from fastapi import APIRouter, Depends
from fastapi.sse import EventSourceResponse
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core.db import get_db
from deepfocus.deps import ensure_conversation_owner, get_current_user_id, prepare_chat
from deepfocus.schemas.conversation import MessageCreate, MessageOut
from deepfocus.services import conversation_service

router=APIRouter()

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
    interrupted = False
    # 必须在 try 之外先定义：没有召回时不会进 sources 分支，
    # 而 finally 里要用它 —— 定义在 try 内会 UnboundLocalError，把正常的流一起带崩
    sources_payload = None
    try:
        async for kind,data in conversation_service.chat_stream(conversation_id, user_id,payload.content):
            if kind == "sources":
                sources_payload = [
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
                    } for c in data
                ]
                yield {"type": "sources", "items": sources_payload}
                continue
            elif kind == "stage":
                yield {"type":"stage","stage":"retrieval","message":"资料检索暂时不可用，本次直接由模型回答"}
                continue
            elif kind == "approval":
                yield {"type": "pending_approval", **data}
                continue
            full+=data
            yield {"type": "delta", "conversation_id": conversation_id, "text": data}
        yield {"type": "end"}
    except asyncio.CancelledError:
        interrupted = True
        raise
    finally:
        if full:
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(
                    conversation_service.save_assistant_message(
                        conversation_id, full, interrupted, sources_payload
                    )
                )

@router.delete("/{conversation_id}",status_code=204)
async def delete_conversation(
    conversation_id: int,
    conversation=Depends(ensure_conversation_owner),
    db: AsyncSession = Depends(get_db),
):
    await conversation_service.delete_conversation(db,conversation)
    return None





