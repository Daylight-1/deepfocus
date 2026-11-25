import logging
import time

from langchain_core.messages import AIMessageChunk, HumanMessage
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.agent.context import AgentContext
from deepfocus.agent.runtime import runtime
from deepfocus.core.config import get_rag_settings
from deepfocus.core.db import SessionLocal
from deepfocus.core.exceptions import ConversationNotFound, SpaceNotFound
from deepfocus.repositories import conversation_repo, message_repo, space_repo, trace_repo
from deepfocus.services.agent import ToolBox, make_tool_trace_writer
from deepfocus.services.rag.rerank import RERANK_ENABLED, search_reranked
from deepfocus.services.rag.retrieval import SECTION_EXPAND_ENABLED, backfill_sections
from deepfocus.services.rag.rewrite import search_with_rewrite

logger = logging.getLogger(__name__)

async def ensure_owner(db: AsyncSession, user_id: int, conversation_id: int):
    conversation = await conversation_repo.get_with_owner(db, user_id, conversation_id)
    if conversation is None:
        raise ConversationNotFound(f"对话「{conversation_id}」不存在")
    return conversation

async def list_conversations(db:AsyncSession,user_id: int, space_id: int):
    space = await space_repo.get_by_id(db, user_id, space_id)  # ← 关键
    if space is None:
        raise SpaceNotFound(f"空间「{space_id}」不存在")
    return await conversation_repo.list_by_space(db,space_id)

async def create_conversation(db:AsyncSession,user_id:int,space_id:int,title:str):
    space = await space_repo.get_by_id(db, user_id, space_id)  # ← 关键
    if space is None:
        raise SpaceNotFound(f"空间「{space_id}」不存在")
    title = (title or "").strip() or "新对话"
    conversation=await conversation_repo.create(db,space_id,title)
    await db.commit()
    await db.refresh(conversation)
    return conversation

async def list_messages(db:AsyncSession,user_id:int,conversation_id:int):
    await ensure_owner(db, user_id, conversation_id)
    return await message_repo.list_messages_by_conversation(db,conversation_id)

async def chat_stream(conversation_id: int, user_id: int,content: str):
    status = "ok"
    primary_n = 0
    chunks = []
    error_note = None
    tool_mode = not get_rag_settings().prepass
    async with SessionLocal() as db:
        ctx = AgentContext(
            user_id=user_id,
            toolbox=ToolBox(db, user_id, telemetry=make_tool_trace_writer(user_id)),
            tool_mode=tool_mode,
        )
        if not tool_mode:  # —— 旧路径原样保留 ——
            started = time.perf_counter()
            try:
                # 检索入口：精排开（2026-11-25 实测 chunkR@6 86.7%→95.0%）→ 多取候选再重排；
                # 否则走普通检索（改写开关默认关，等价于原始 search）。
                if RERANK_ENABLED:
                    chunks = await search_reranked(db, user_id, content)
                else:
                    chunks = await search_with_rewrite(db, user_id, content)
                primary_n = len(chunks)  # ← 原始召回条数，后面 trace 要用
                status = "empty" if not chunks else "ok"
                if SECTION_EXPAND_ENABLED and chunks:
                    try:
                        chunks = await backfill_sections(db, user_id, chunks)
                    except Exception:
                        # 回填是锦上添花：它挂了不能把整轮降级成「没有资料」
                        logger.warning("按节回填失败，回退到原始召回", exc_info=True)
            except Exception as exc:
                status = "degraded"
                error_note = f"{type(exc).__name__}: {exc}"[:200]
                await db.rollback()
                logger.warning("RAG 检索失败", exc_info=True)
            await trace_repo.create(
                db,
                user_id=user_id,
                kind="rag",
                query=content,
                payload={
                    "status": status,
                    "error_note": error_note,
                    "chunks": [
                        {"chunk_id": c["chunk_id"], "source_name": c["source_name"],
                         "heading": c["heading"], "score": round(c["score"], 4)}
                        for c in chunks
                    ],
                    "top_k": primary_n,  # 原来写 len(chunks)，会变成 9
                    "context_chunks": len(chunks),  # 新：模型真正看到的条数
                    "backfilled": sum(1 for c in chunks if c.get("backfilled")),  # 新：加了几条
                    "section_expand": SECTION_EXPAND_ENABLED,  # 新：这一轮开没开
                    "min_score": 0.5,
                },
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
            await db.commit()

            # 旧路径的引用在进图之前就拿到了（工具模式靠 after_tools 的 custom 事件）
            if status == "degraded":
                yield "stage", {"kind": "retrieval_degraded"}
            elif chunks:
                yield "sources", chunks

        state = {
            "messages": [HumanMessage(content=content)],
            "mode": "chat",
            "retrieved": chunks if not tool_mode else [],
            "tool_rounds": 0,
            "cited_chunks": [],
            "revision_round": 0,
        }
        config = {"configurable": {"thread_id": str(conversation_id)}, "recursion_limit": 22}

        pushed, interrupted = False, None
        async for mode, payload in runtime.graph.astream(
                state, config, context=ctx, stream_mode=["messages", "custom", "updates"]
        ):
            if mode == "messages":
                chunk, _meta = payload  # ← 多模式下是元组，别按单模式解包
                if isinstance(chunk, AIMessageChunk) and chunk.content:
                    yield "delta", chunk.content
            elif mode == "custom":
                if payload.get("type") == "sources":
                    yield "sources", payload["items"]
                    pushed = True
            elif mode == "updates" and "__interrupt__" in payload:
                interrupted = payload["__interrupt__"][0].value

        if interrupted is not None:
            yield "approval", {**interrupted, "thread_id": str(conversation_id)}
        if not pushed and tool_mode:  # 兜底：custom 没接上时补一次
            snap = await runtime.graph.aget_state(config)
            cited = snap.values.get("cited_chunks") or []
            if cited:
                yield "sources", cited

async def save_user_message(db, conversation_id, content) -> None:
    """用请求级 session，在流开始前调用"""
    await message_repo.create(db, conversation_id, "user", content)
    await db.commit()


async def save_assistant_message(conversation_id, content, interrupted, sources=None) -> None:
    """流结束后调用，必须自己开 session。sources 是这轮 RAG 召回的明细，落库才能扛住刷新"""
    async with SessionLocal() as db:      # ← 新 session
        await message_repo.create(
            db, conversation_id, "assistant", content, interrupted=interrupted, sources=sources
        )
        await db.commit()

async def begin_chat_turn(db, user_id, conversation_id, content) -> str | None:
    conversation = await ensure_owner(db, user_id, conversation_id)   # 记得让它 return 对象
    new_title = None
    if conversation.title in (None, "", "新对话"):
        new_title = content[:14]
        conversation.title = new_title
    await save_user_message(db, conversation_id, content)   # 内部 commit
    return new_title

async def delete_conversation(db, conversation) -> None:
    conv_id = conversation.id
    await conversation_repo.delete(db, conversation)
    await db.commit()
    checkpointer = runtime.checkpointer  # ← 清 checkpoint thread
    if checkpointer is not None:
        try:
            await checkpointer.adelete_thread(str(conv_id))
        except Exception:
            logger.warning("清理 checkpoint thread 失败 conv=%s", conv_id, exc_info=True)
    return None







