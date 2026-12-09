import asyncio
import logging
import os
import re
import time

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.agent.context import AgentContext
from deepfocus.agent.llm import build_chat_model
from deepfocus.agent.runtime import runtime
from deepfocus.agent.multi_agent import enabled as multi_agent_enabled
from deepfocus.agent.skills import get_skill, skill_from_content
from deepfocus.core.config import get_rag_settings
from deepfocus.core.db import SessionLocal
from deepfocus.core.exceptions import (
    ConversationNotFound,
    SkillNotFound,
    SpaceNotFound,
    SubjectNotFound,
    ToolArgsInvalid,
)
from deepfocus.models import Conversation
from deepfocus.repositories import (
    attempt_repo,
    conversation_repo,
    message_repo,
    space_repo,
    subject_repo,
    trace_repo,
)
from deepfocus.services import user_setting_service
from deepfocus.services.agent import (
    ToolBox,
    build_mcp_proxy_tools,
    load_tool_specs,
    make_tool_trace_writer,
    wrap_toolbox,
)
from deepfocus.services.memory import build_context as build_memory_context
from deepfocus.services.rag.rerank import RERANK_ENABLED, search_reranked
from deepfocus.services.rag.retrieval import SECTION_EXPAND_ENABLED, backfill_sections
from deepfocus.services.rag.rewrite import search_with_rewrite

logger = logging.getLogger(__name__)


async def _agent_ctx(
    user_id: int,
    tool_mode: bool = True,
    space_id: int | None = None,
    subject_id: int | None = None,
    llm=None,
    conversation_id: int | None = None,
    read_only: bool | None = None,
) -> AgentContext:
    """每请求造一次：工具箱持 session 工厂（每个工具调用自己开 session）。

    space_id 是**记忆边界**：检索、计划、统计都只在这个空间内；None = 还没空间化完的旧调用。
    conversation_id 只用于工具留痕（评测把工具调用串回会话），不影响工具行为。
    read_only=True 时工具箱在入口拒绝写操作；默认读 `EVAL_READ_ONLY` 环境变量（评测/演示用）。
    """
    if read_only is None:
        read_only = os.getenv("EVAL_READ_ONLY") == "1"
    local = ToolBox(
        SessionLocal,
        user_id,
        telemetry=make_tool_trace_writer(user_id, conversation_id),
        space_id=space_id,
        llm=llm,
        read_only=read_only,
    )
    mcp_specs = await load_tool_specs(user_id, space_id)
    tools = None
    if mcp_specs:
        # MCP proxy tools 执行时从当前 ctx 取 token；本地同名工具被替换，
        # 其余本地写/出题/记忆工具保留。
        from deepfocus.agent.tools import ALL_TOOLS

        mcp_tools = build_mcp_proxy_tools(mcp_specs)
        mcp_names = {t.name for t in mcp_tools}
        tools = mcp_tools + [t for t in ALL_TOOLS if t.name not in mcp_names]
    return AgentContext(
        user_id=user_id,
        toolbox=wrap_toolbox(local, user_id=user_id, space_id=space_id),
        tools=tools,
        tool_mode=tool_mode,
        space_id=space_id,
        llm=llm,
        read_only=read_only,
    )


async def _conversation_subject_id(conversation_id: int) -> int | None:
    """对话所属科目（2026-11-28）：出题/检索按它收窄；None = 未分类。"""
    async with SessionLocal() as db:
        # 和 `_conversation_space_id` 用同一种取法（execute + scalar_one_or_none），
        # 这样测试里的 FakeSession 只要实现 execute 就能覆盖
        row = (
            await db.execute(
                select(Conversation.subject_id).where(Conversation.id == conversation_id)
            )
        ).scalar_one_or_none()
    return int(row) if row is not None else None


async def _conversation_space_id(conversation_id: int) -> int | None:
    """会话属于哪个空间 —— 检索/工具的作用域从这里来。"""
    async with SessionLocal() as db:
        return (
            await db.execute(select(Conversation.space_id).where(Conversation.id == conversation_id))
        ).scalar_one_or_none()


async def _thread_id(conversation_id: int) -> str:
    """会话的 checkpoint thread_id（UUID，与自增 id 解耦）。"""
    async with SessionLocal() as db:
        tid = await db.scalar(
            select(Conversation.thread_id).where(Conversation.id == conversation_id)
        )
    return tid or str(conversation_id)


async def _agent_config(conversation_id: int) -> dict:
    # 步数算术（2026-12-08 加 planner / reviewer 后重算）：
    #   dispatch(1) + planner(1) + 每轮工具循环 3 步 × 8 轮(24) + write_answer(1) + reviewer(1) + accept(1) = 29
    #   + reviewer 打回一轮(chat_model + write_answer + reviewer = 3) = 32
    #   + accept 验收失败修一次(chat_model…+ write_answer + reviewer + accept ≈ 4~8) = 36~40
    # 取 44 留一档余量：36 在"既打回又验收失败"时会贴边，撞 `GraphRecursionError` 比走 fallback 难查。
    return {
        "configurable": {"thread_id": await _thread_id(conversation_id)},
        "recursion_limit": 44,
    }


async def _user_llm(user_id: int):
    """BYOK：用户配了自己的 Key 就用他的模型，否则返回 None（节点回落服务端默认）。"""
    try:
        async with SessionLocal() as db:
            cfg = await user_setting_service.get_llm_config(db, user_id)
        # 不论用谁的 Key：模型名按用户偏好来（服务端 Key 时也一样）
        return build_chat_model(
            api_key=cfg["api_key"],
            base_url=cfg["base_url"],
            model=cfg["model"],
        )
    except Exception:  # noqa: BLE001
        logger.warning("读取用户模型设置失败，本轮用服务端默认 Key", exc_info=True)
    return None


async def _settle_pending(config: dict, ctx: AgentContext) -> str | None:
    """把上一轮没被回应的中断收尾（按 reject），再开始新的一轮。

    不这么做的话：用户在确认卡上没点、直接发下一条消息，新的一轮会让挂起的 task 被丢弃，
    历史里留下"有 tool_calls、没有 ToolMessage"的 AIMessage，下一次真实模型调用直接 400（PITFALLS #34）。

    ⭐ 2026-12-09：返回收尾时生成的回答文本（没有就 None）。
    以前这个返回值被丢掉，于是产生一条"**幽灵消息**"：图跑完了 write_answer/accept，
    这段回答进了 checkpoint（模型下一轮能看见），却没推给用户、也没落库（用户看不见）——
    模型可能接着说"我刚才说过…"，而用户一脸茫然。调用方现在会把它落库并标注 `auto_settled`。
    """
    snap = await runtime.graph.aget_state(config)
    if not snap.next:
        return None
    logger.info("上一轮还有未处理的中断，先按 reject 收尾")
    result = await runtime.graph.ainvoke(
        Command(resume={"decision": "reject", "message": "用户没有确认，直接开始了新的话题"}),
        config,
        context=ctx,
    )
    for message in reversed((result or {}).get("messages") or []):
        if isinstance(message, AIMessage) and isinstance(message.content, str) and message.content.strip():
            return message.content.strip()
    return None


_THINK_RE = re.compile(r"^\s*<(think|thinking)>.*?</\1>\s*", re.S | re.I)
_THINK_WORD_RE = re.compile(r"^\s*(thinking|think)\s*[:：]?\s*", re.I)


def _strip_think(text: str) -> str:
    """去掉开头的思考块（`<think>…</think>` / `thinking`）。

    deepseek-v4.1-flash 在"讲评"这类短指令下会先吐一段草稿，
    提示词压了两轮都压不住，只好在流式这一层兜底（只处理**开头**）。
    """
    if not text:
        return text
    out = _THINK_RE.sub("", text, count=1)
    out = _THINK_WORD_RE.sub("", out, count=1)
    return out


async def _stream_graph(inputs, config: dict, ctx: AgentContext, conversation_id: int):
    """把图的事件翻成 (kind, data) —— chat 和 resume 共用同一套输出契约。"""
    pushed, interrupted, streamed = False, None, False
    graph = runtime.graph_for(getattr(ctx, "tools", None))
    # 流式开头缓冲：攒够 200 字（或流结束）后清洗一次 think 前缀，再逐块推
    pending, flushed = "", False
    # ⭐ 2026-12-09：多智能体开着 + 非讲评轮时，**不在这一层把 `write_answer` 的 token 推出去**。
    # 为什么：审稿在写作之后，只要草稿的 token 到了前端，用户就先读了废稿；打回重写后会变成
    # "废稿 + 重写"两段（外部审查 #7）。实测 `write_answer` 内部的模型调用仍会有 chunk 冒出来
    # （即使我们用的是 `ainvoke`），所以必须在输出侧拦。
    # 通过审稿后的正文由 reviewer 的 `answer_text` 事件一次性推（`_publish`）。
    quiz_turn = bool(inputs.get("quiz_feedback")) if isinstance(inputs, dict) else False
    block_write_stream = multi_agent_enabled() and not quiz_turn
    async for mode, payload in graph.astream(
        inputs, config, context=ctx, stream_mode=["messages", "custom", "updates"]
    ):
        if mode == "messages":
            chunk, _meta = payload  # ← 多模式下是元组，别按单模式解包
            node = (_meta or {}).get("langgraph_node")
            want = "write_answer" if ctx.tool_mode else "chat_model"
            if block_write_stream and want == "write_answer":
                want = None      # 屏蔽草稿的 token 流（审过之后才由 answer_text 推）
            if (
                isinstance(chunk, AIMessageChunk)
                and chunk.content
                and node == want
                and not getattr(chunk, "tool_call_chunks", None)
            ):
                streamed = True
                if not flushed:
                    pending += chunk.content
                    head = pending.lstrip().lower()
                    suspicious = head.startswith(("<think", "thinking", "思考"))
                    if not suspicious:
                        flushed = True
                        out, pending = pending, ""
                        if out:
                            yield "delta", out
                        continue
                    if len(pending) < 400 and "" not in head:
                        continue
                    cleaned = _strip_think(pending)
                    flushed = True
                    pending = ""
                    if cleaned:
                        yield "delta", cleaned
                    continue
                yield "delta", chunk.content
        elif mode == "custom":
            kind_ = payload.get("type")
            if kind_ == "sources":
                yield "sources", payload["items"]
                pushed = True
            elif kind_ == "quiz":
                # AI 出题卡片（只含题干+选项，不含答案）
                yield "quiz", payload["items"]
                pushed = True
            elif kind_ == "thought":
                # 决策层每步的"为什么"（2026-11-27）：和正文分开，前端放过程区
                yield "thought", payload
            elif kind_ == "task":
                # 任务合同 / 步骤：前端渲染任务卡，不算正文
                yield "task", payload
            elif kind_ == "fallback_text":
                # 兜底话术主动推（2026-12-09）：已经流式写过正文时，updates 分支不会再推
                # fallback 的 AIMessage；不在这里推，用户就看不到"没通过验收/被中止"。
                # ⚠️ 必须把 streamed 置真，否则 updates 分支会把同一条消息再推一遍。
                streamed = True
                yield "delta", payload.get("text") or ""
            elif kind_ == "answer_text":
                # 审稿通过的正文（2026-12-09）：多智能体开着时 write_answer 不流式，
                # 由 reviewer 审过之后一次性推这里。用户因此只看到"最终版"，
                # 不会先读到被打回的草稿。
                streamed = True
                yield "delta", payload.get("text") or ""
        elif mode == "updates":
            if "__interrupt__" in payload:
                interrupted = payload["__interrupt__"][0].value
            elif not streamed:
                # ⭐ 2026-11-27：决策层换成结构化输出后，模型不再产生 token 流，
                # 正文只是被追加进 messages 的一条 AI 消息。不在这里捞出来，前端收不到任何东西。
                # 三个条件缺一不可：
                #   not streamed          → 否则旧路径会推两遍（正文重复）
                #   not m.tool_calls      → 否则"动作"消息里的 thought 会被当成正文推出去
                #   isinstance AIMessage  → 否则 ToolMessage 的工具结果也会被当正文
                for upd in payload.values():
                    for msg in (upd or {}).get("messages") or []:
                        if isinstance(msg, AIMessage) and msg.content and not msg.tool_calls:
                            streamed = True
                            yield "delta", msg.content

    if pending and not flushed:
        cleaned = _strip_think(pending)
        if cleaned:
            yield "delta", cleaned

    if interrupted is not None:
        yield "approval", {**interrupted, "thread_id": config["configurable"]["thread_id"]}
    elif not pushed:
        snap = await graph.aget_state(config)
        cited = snap.values.get("cited_chunks") or []
        if cited:
            yield "sources", cited

async def ensure_owner(db: AsyncSession, user_id: int, conversation_id: int):
    conversation = await conversation_repo.get_with_owner(db, user_id, conversation_id)
    if conversation is None:
        raise ConversationNotFound(f"对话「{conversation_id}」不存在")
    return conversation

async def list_conversations(
    db: AsyncSession, user_id: int, space_id: int, subject_id: int | None = None
):
    """列空间内的对话；`subject_id` 给了就只要该科目的（侧栏分组用）。"""
    space = await space_repo.get_by_id(db, user_id, space_id)  # ← 关键
    if space is None:
        raise SpaceNotFound(f"空间「{space_id}」不存在")
    return await conversation_repo.list_by_space(db, space_id, subject_id=subject_id)

async def _clear_stale_thread(thread_id: str) -> None:
    """新对话拿到 thread_id 后，清掉同 id 的历史 checkpoint。

    正常 UUID 不会撞；这里保留为防御（旧数据/手工写入/未来 id 策略变化）。
    **删除失败不能静默放行**，否则第一轮就可能继承旧状态。
    """
    checkpointer = runtime.checkpointer
    if checkpointer is None:
        return
    last_error = None
    for attempt in range(2):
        try:
            await checkpointer.adelete_thread(str(thread_id))
            return
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            logger.warning(
                "清理新对话的旧 checkpoint 失败 thread=%s attempt=%d",
                thread_id, attempt + 1, exc_info=True,
            )
    raise RuntimeError("初始化对话失败：清理旧会话状态失败，请重试") from last_error


async def create_conversation(
    db: AsyncSession, user_id: int, space_id: int, title: str, subject_id: int | None = None
):
    space = await space_repo.get_by_id(db, user_id, space_id)  # ← 关键
    if space is None:
        raise SpaceNotFound(f"空间「{space_id}」不存在")
    if subject_id is not None:
        subject = await subject_repo.get_by_id(db, user_id, subject_id)
        if subject is None or subject.space_id != space_id:
            # 不能把对话挂到别的空间的科目：侧栏按当前空间分组会找不到它
            raise SubjectNotFound("科目不存在或不属于当前空间")
    title = (title or "").strip() or "新对话"
    conversation = await conversation_repo.create(db, space_id, title, subject_id=subject_id)
    # 先清旧 thread，再提交对话行：清理失败时整行回滚，不会留下“新对话继承旧状态”
    await _clear_stale_thread(conversation.thread_id)
    await db.commit()
    await db.refresh(conversation)
    return conversation

async def list_messages(db:AsyncSession,user_id:int,conversation_id:int):
    await ensure_owner(db, user_id, conversation_id)
    return await message_repo.list_messages_by_conversation(db,conversation_id)

async def _chat_stream_impl(
    conversation_id: int, user_id: int, content: str, skill: str | None = None
):
    status = "ok"
    primary_n = 0
    chunks: list[dict] = []
    error_note = None
    tool_mode = not get_rag_settings().prepass

    # 技能（2026-12-08）：显式参数优先，其次认消息开头的 `/技能名`。
    # 未知技能在**这里**就抛（变成 error 事件），不许静默回落到全量工具 ——
    # 用户以为技能生效了、其实没有，是这类功能最典型的坑。
    skill_name = (skill or "").strip() or skill_from_content(content)
    skill_spec = get_skill(skill_name) if skill_name else None
    if skill_spec is not None:
        # 让前端知道"这一轮技能真的生效了"（2026-12-08）。放在最前面：
        # 它比任何正文都早，界面可以立刻把技能标在消息上。
        yield "skill", {"name": skill_spec.name, "description": skill_spec.description}

    # 工具箱只持 session 工厂：**每次工具调用自己开一个 session**。
    # 不能像以前那样把请求级 session 塞进去 —— ToolNode 会 gather 并发调多个工具，
    # 共用一个 AsyncSession 会报 concurrent operations are not permitted（实测过）。
    space_id = await _conversation_space_id(conversation_id)
    subject_id = await _conversation_subject_id(conversation_id)
    user_llm = await _user_llm(user_id)
    ctx = await _agent_ctx(
        user_id, tool_mode, space_id=space_id, subject_id=subject_id,
        llm=user_llm, conversation_id=conversation_id,
    )
    if skill_spec is not None:
        ctx.skill = skill_spec
    # 三层记忆（global / space / session）→ 一段文本；读不到就空串，不影响对话
    async with SessionLocal() as _mdb:
        ctx.memory_block = await build_memory_context(
            _mdb, user_id=user_id, space_id=space_id, conversation_id=conversation_id
        )

    if not tool_mode:  # —— 旧路径：检索在进图之前，只在这段占用一次连接 ——
        started = time.perf_counter()
        async with SessionLocal() as db:
            try:
                # 检索入口：精排开（2026-11-25 实测 chunkR@6 86.7%→95.0%）→ 多取候选再重排；
                # 否则走普通检索（改写开关默认关，等价于原始 search）。
                if RERANK_ENABLED:
                    chunks = await search_reranked(
                        db, user_id, content, space_id=space_id, llm=user_llm
                    )
                else:
                    chunks = await search_with_rewrite(
                        db, user_id, content, space_id=space_id, llm=user_llm
                    )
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
                conversation_id=conversation_id,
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

        # 连接已还回池之后再往外推事件：别持着 session 等消费者
        if status == "degraded":
            yield "stage", {"kind": "retrieval_degraded"}
        elif chunks:
            yield "sources", chunks

    state = {
        "messages": [HumanMessage(content=content)],
        "quiz_feedback": {},
        "retrieved": chunks if not tool_mode else [],
        "tool_rounds": 0,
        "cited_chunks": [],
        # 技能名跟着 state 走：resume（确认卡之后）不经过 dispatch，只有 checkpoint 里的
        # state 能让"本轮只许用这些工具"继续成立（见 agent/skills/apply.py 的注释）。
        "skill": skill_spec.name if skill_spec is not None else "",
    }
    config = await _agent_config(conversation_id)

    if tool_mode:
        # 上一轮如果还挂着中断（用户没点确认就直接发消息），先收尾，别留下孤立 tool_calls
        settled = await _settle_pending(config, ctx)
        if settled:
            # 收尾会跑完 write_answer/accept，生成本轮之外的一段回答。
            # 它已经在 checkpoint 里（模型看得见），必须让用户也看得见，否则就是"幽灵消息"。
            # interrupted=True + meta.auto_settled：前端可以把它渲染成"上一轮已自动收尾"。
            await save_assistant_message(
                conversation_id, settled, True, meta={"auto_settled": True}
            )

    async for kind, data in _stream_graph(state, config, ctx, conversation_id):
        yield kind, data


async def chat_stream(
    conversation_id: int, user_id: int, content: str, skill: str | None = None
):
    """整轮兜底：setup / prepass / 中断收尾 / 图执行任一失败，都变成可见的 error 事件。"""
    try:
        async for kind, data in _chat_stream_impl(conversation_id, user_id, content, skill):
            yield kind, data
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("chat_stream 失败 conv=%s", conversation_id)
        code = getattr(exc, "code", type(exc).__name__)
        message = getattr(exc, "message", None) or "本轮回答失败，请重试。"
        yield "error", {"message": message, "code": code}


async def pending_approval(conversation_id: int) -> dict | None:
    """这个会话现在有没有"等着人点头"的中断（刷新页面后靠它把确认卡捞回来）。

    为什么需要：中断只活在 checkpoint 里，SSE 那条流结束就没了。用户刷新/切走再回来，
    消息列表里没有助手消息（中断时没产出正文），卡片自然也不在 —— 但中断还挂着，
    用户既看不到卡片、也发不了新消息（发新消息会被 _settle_pending 当成"不要了"收尾）。
    """
    config = await _agent_config(conversation_id)
    snap = await runtime.graph.aget_state(config)
    interrupts = getattr(snap, "interrupts", None) or ()
    if not interrupts:
        return None
    value = getattr(interrupts[-1], "value", None) or {}
    return {**value, "thread_id": config["configurable"]["thread_id"]}


async def _resume_stream_impl(
    conversation_id: int, user_id: int, decision: str, message: str = "", days: list[dict] | None = None
):
    """用户在确认卡上点了「确认保存 / 改一下 / 不要这版」之后，把中断恢复继续跑。

    resume **必须重新传 context**（中断不保存上下文，只传 config 时工具里
    `runtime.context` 是 None → AttributeError → 整轮失败，PITFALLS #19）。

    decision 走结构化载荷：
      {"decision": "approve"}
      {"decision": "edit", "days": [...]}   ← 用户就地改过的整份条目（2026-11-28）
      {"decision": "reject", "message": "…"}
    拒绝理由会回灌给模型，它据此重排 —— 只传 False 的话它只会原样再排一遍。
    """
    space_id = await _conversation_space_id(conversation_id)
    subject_id = await _conversation_subject_id(conversation_id)
    user_llm = await _user_llm(user_id)
    ctx = await _agent_ctx(
        user_id, space_id=space_id, subject_id=subject_id,
        llm=user_llm, conversation_id=conversation_id,
    )
    async with SessionLocal() as _mdb:
        ctx.memory_block = await build_memory_context(
            _mdb, user_id=user_id, space_id=space_id, conversation_id=conversation_id
        )
    config = await _agent_config(conversation_id)

    # 确认卡之后这一轮仍然属于"同一个技能"（技能名在 checkpoint 的 state 里，
    # 见 agent/skills/apply.py）。从状态里读出来再推一次，前端才知道这轮也受白名单约束。
    try:
        snap = await runtime.graph.aget_state(config)
        name = (snap.values or {}).get("skill") or ""
        if name:
            spec = get_skill(name)
            yield "skill", {"name": spec.name, "description": spec.description}
            ctx.skill = spec
    except SkillNotFound:
        # 技能在部署中被删了：不让整个恢复流程失败，白名单退化成全量
        logger.warning("恢复时技能已不存在 name=%s", name, exc_info=True)
    except Exception:  # noqa: BLE001 —— 读状态失败不该阻断恢复
        logger.warning("恢复时读取技能失败", exc_info=True)

    payload: dict = {"decision": decision}
    if message:
        payload["message"] = message
    if days is not None:
        payload["days"] = days

    async for kind, data in _stream_graph(Command(resume=payload), config, ctx, conversation_id):
        yield kind, data


async def resume_stream(
    conversation_id: int, user_id: int, decision: str, message: str = "", days: list[dict] | None = None
):
    """确认卡之后的整轮兜底：和 `chat_stream` 一样，失败要变成可见的 error 事件。

    不兜底的话，SSE 会在恢复图执行时直接断掉，前端只看到卡片消失、没有报错，
    用户会以为"点了确认但什么都没发生"。
    """
    try:
        async for kind, data in _resume_stream_impl(
            conversation_id, user_id, decision, message, days
        ):
            yield kind, data
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("resume_stream 失败 conv=%s", conversation_id)
        code = getattr(exc, "code", type(exc).__name__)
        error_message = getattr(exc, "message", None) or "继续处理失败，请重试。"
        yield "error", {"message": error_message, "code": code}


async def save_user_message(db, conversation_id, content, meta=None) -> None:
    """用请求级 session，在流开始前调用。

    `meta` 目前只放技能标记（2026-12-08）：`{"skill": "study-plan"}`，
    刷新后前端靠它显示"这条消息用了哪个技能"。
    """
    await message_repo.create(db, conversation_id, "user", content, meta=meta or {})
    await db.commit()


async def save_assistant_message(
    conversation_id, content, interrupted, sources=None, meta=None
) -> None:
    """流结束后调用，必须自己开 session。

    `sources` = 本轮引用；`meta` = 出题卡片/讲解（`{"quiz": [...], "explain": "..."}`）。
    两者都必须落库 —— 否则刷新后卡片和引用都消失（实测）。
    """
    async with SessionLocal() as db:      # ← 新 session
        await message_repo.create(
            db,
            conversation_id,
            "assistant",
            content,
            interrupted=interrupted,
            sources=sources,
            meta=meta or {},
        )
        await db.commit()

async def begin_chat_turn(db, user_id, conversation_id, content, skill: str | None = None) -> str | None:
    conversation = await ensure_owner(db, user_id, conversation_id)   # 记得让它 return 对象
    new_title = None
    if conversation.title in (None, "", "新对话"):
        new_title = content[:14]
        conversation.title = new_title
    # 技能标记跟着用户消息一起落库（2026-12-08）：显式参数优先，其次认正文 `/技能名`。
    # ⚠️ 这里**不校验**技能是否存在（校验在 chat_stream，未知技能要变成可见的 error 事件）；
    # 名字先记下来，前端至少能显示"你点名了哪个技能"。
    used = (skill or "").strip() or skill_from_content(content)
    await save_user_message(       # 内部 commit
        db, conversation_id, content, meta={"skill": used} if used else None
    )
    return new_title

async def move_conversation(db: AsyncSession, conversation, subject_id: int | None) -> None:
    """把对话挪到另一个科目（null = 未分类）。

    ⚠️ 只改归属，不校验科目是否属于同一空间 —— 由路由层用 `ensure_conversation_owner`
    拿到对话后，再按它的 space_id 校验一次（见 `move_conversation` 路由）。
    """
    conversation.subject_id = subject_id
    await db.commit()


async def _delete_checkpoint_thread(thread_id: str, attempts: int = 3) -> bool:
    """删一个 checkpoint 线程；失败重试，返回最终是否清干净。

    会话行已经删了，checkpoint 清理失败不该让用户看到 500 —— 但也不能静默：
    留着一条孤儿 thread 虽然不会串会话（UUID），却会一直占库。
    重试仍失败时由调用方记 error 日志，`scripts/gc_checkpoints.py` 可以批量回收。
    """
    checkpointer = runtime.checkpointer
    if checkpointer is None:
        return True
    for attempt in range(attempts):
        try:
            await checkpointer.adelete_thread(str(thread_id))
            return True
        except Exception:  # noqa: BLE001
            logger.warning(
                "清理 checkpoint thread 失败 thread=%s attempt=%d",
                thread_id, attempt + 1, exc_info=True,
            )
            if attempt + 1 < attempts:
                await asyncio.sleep(0.2 * (attempt + 1))
    return False


async def delete_conversation(db, conversation) -> None:
    conv_id = conversation.id
    thread_id = conversation.thread_id or str(conv_id)
    await conversation_repo.delete(db, conversation)
    await db.commit()
    if not await _delete_checkpoint_thread(thread_id):
        # 不抛：会话已经删掉了，抛 500 只会让用户以为没删成功、再点一次
        logger.error(
            "checkpoint thread 清理失败，已留孤儿 thread=%s conv=%s；"
            "可运行 scripts/gc_checkpoints.py 回收",
            thread_id, conv_id,
        )
    return None


async def quiz_followup_stream(
    conversation_id: int, user_id: int, answers: list[dict], answered: list[dict] | None = None
):
    """讲评的**整轮兜底**（2026-12-09 补）。

    为什么必须有：`chat_stream` / `resume_stream` 都有这层，唯独讲评漏了。
    讲评里任何一步抛错（模型 429、DB 抖动、题目被删）都会让 SSE **静默断流** ——
    前端显示"正在讲解…"然后什么都不出现，用户以为是自己网的问题。
    """
    try:
        async for kind, data in _quiz_followup_impl(conversation_id, user_id, answers, answered):
            yield kind, data
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("quiz_followup_stream 失败 conv=%s", conversation_id)
        yield "error", {
            "message": getattr(exc, "message", None) or "讲评失败，请重试。",
            "code": getattr(exc, "code", type(exc).__name__),
        }


async def _quiz_followup_impl(
    conversation_id: int, user_id: int, answers: list[dict], answered: list[dict] | None = None
):
    """用户把一轮卡片**全部答完** → 一次性讲评。

    ⭐ 不写用户消息、不拼 HumanMessage：作答上下文作为 `state["quiz_feedback"]` 注入。
    ⭐ 也不再自动出新题（之前一轮能连出好几道，用户明确不要）。
    ⭐ `answered` 可由调用方传入（API 先算 `answer_meta`，简答题只判一次，
      避免讲评时再调一次 rubric 模型）。
    """
    if answered is None:
        answered = await answer_meta(user_id, answers)

    items: list[dict] = [
        {
            "stem": a.get("stem") or "",
            "options": list(a.get("options") or []),
            "question_type": a.get("question_type") or "single",
            "answer": a.get("answer") or {},
            "user_answer": a.get("user_answer") or {},
            "correct": bool(a.get("correct")),
            "score": a.get("score"),
            "max_score": a.get("max_score"),
            "feedback": a.get("feedback") or "",
            "points": a.get("points") or [],
            "final_ok": a.get("final_ok"),
            "explanation": a.get("explanation") or "",
        }
        for a in answered
    ]
    if not items:
        raise ConversationNotFound("这些题目都不存在")

    tool_mode = not get_rag_settings().prepass
    # #13：讲评依赖 agent 模式（要读 quiz_feedback 短路到 write_answer）。
    # 旧预取路径（RAG_PREPASS=1）不认这个字段，硬跑只会拿旧历史再答一遍原问题。
    if not tool_mode:
        raise ToolArgsInvalid("讲评功能需要 agent 模式（RAG_PREPASS=0）")
    space_id = await _conversation_space_id(conversation_id)
    subject_id = await _conversation_subject_id(conversation_id)
    ctx = await _agent_ctx(
        user_id, tool_mode, space_id=space_id, subject_id=subject_id,
        llm=await _user_llm(user_id), conversation_id=conversation_id,
    )
    async with SessionLocal() as _mdb:
        ctx.memory_block = await build_memory_context(
            _mdb, user_id=user_id, space_id=space_id, conversation_id=conversation_id
        )

    config = await _agent_config(conversation_id)
    # #4：会话里可能挂着待确认的中断（比如排计划），直接跑讲评会丢弃挂起 task，
    # 留下 "有 tool_calls、没有 ToolMessage" 的历史，下一次模型调用直接 400。
    if tool_mode:
        settled = await _settle_pending(config, ctx)
        if settled:
            # 同上：讲评前把上一个未确认的中断收尾，产生的回答也要落库，别留幽灵消息
            await save_assistant_message(
                conversation_id, settled, True, meta={"auto_settled": True}
            )

    inputs = {"messages": [], "quiz_feedback": {"items": items}}
    async for kind, data in _stream_graph(inputs, config, ctx, conversation_id):
        yield kind, data


async def answer_meta(user_id: int, answers: list[dict], llm=None) -> list[dict]:
    """批量作答结果（给消息 meta 用）：正确选项 / 是否答对 / 用户作答 / 解析。

    简答题要按 rubric 调模型判分；调用方传入 `llm` 可复用 BYOK 模型。
    """
    from deepfocus.services import question_service

    out: list[dict] = []
    async with SessionLocal() as db:
        for a in answers:
            qid = int(a["question_id"])
            q = await question_service.get_question(db, user_id, qid)
            if q is None:
                continue
            qtype = q.question_type or "single"
            attempt = None
            if a.get("attempt_id"):
                attempt = await attempt_repo.get_by_id(db, user_id, int(a["attempt_id"]))
                if attempt and attempt.question_id != qid:
                    attempt = None

            if qtype in ("short", "calc") and attempt is not None:
                # /answer 已经判过并把结果存进 attempt；讲评直接读，不再调一次模型
                verdict = {
                    "correct": attempt.correct,
                    "score": attempt.score,
                    "max_score": attempt.max_score,
                    "feedback": attempt.feedback,
                    "points": attempt.points or [],
                    "final_ok": attempt.final_ok,
                    "answer_index": None,
                    "question_type": qtype,
                    "answer": q.answer,
                }
            elif qtype == "short":
                try:
                    verdict = await question_service.judge_short_question(
                        q, a.get("text") or "", llm=llm
                    )
                except Exception as exc:  # noqa: BLE001
                    verdict = {
                        "correct": False, "score": 0, "max_score": 0,
                        "feedback": f"判分失败：{exc}", "points": [],
                        "answer_index": None, "question_type": "short", "answer": q.answer,
                    }
            elif qtype == "calc":
                try:
                    verdict = await question_service.judge_calc_question(
                        q, a.get("text") or "", a.get("final") or "", llm=llm
                    )
                except Exception as exc:  # noqa: BLE001
                    verdict = {
                        "correct": False, "score": 0, "max_score": 0,
                        "feedback": f"判分失败：{exc}", "points": [], "final_ok": None,
                        "answer_index": None, "question_type": "calc", "answer": q.answer,
                    }
            else:
                verdict = question_service.judge_answer(
                    q,
                    choice=a.get("choice"),
                    choices=a.get("choices"),
                    value=a.get("value"),
                    text=a.get("text"),
                    blanks=a.get("blanks"),
                )
            out.append(
                {
                    "question_id": qid,
                    "attempt_id": attempt.id if attempt else a.get("attempt_id"),
                    "question_type": qtype,
                    "stem": q.stem,
                    "options": list(q.options or []),
                    "answer": verdict["answer"],
                    "answer_index": verdict["answer_index"],
                    "user_answer": {
                        k: v for k, v in a.items()
                        if k not in ("question_id", "attempt_id")
                    },
                    "correct": verdict["correct"],
                    "score": verdict.get("score"),
                    "max_score": verdict.get("max_score"),
                    "feedback": verdict.get("feedback") or "",
                    "points": verdict.get("points") or [],
                    "final_ok": verdict.get("final_ok"),
                    "explanation": q.explanation or "",
                }
            )
    return out


async def append_assistant_message(
    conversation_id: int,
    text: str,
    quiz_items: list | None = None,
    answered: list | None = None,
    question_ids: list | None = None,
    idempotency_key: str | None = None,
) -> None:
    """把讲评写进**卡片所在的那条 assistant 消息**（2026-11-28）。

    两个关键点（reviewer #1 / #2）：
    - 讲评**只写 `meta["explain"]`，不再拼进 `content`**：否则刷新后前端会同时渲染
      `content` 和 `explain`，同一段讲评显示两遍，且位置从"卡片下方"跳到"卡片上方"。
    - 目标消息按**题目 id** 找（`meta.quiz` 里含这些题的那条），不是"最后一条"：
      否则用户出完题先聊别的、再回来答题，讲评会写到另一条消息上，卡片那条丢失 answers。
    """
    async with SessionLocal() as db:
        target = None
        if question_ids:
            target = await message_repo.find_assistant_with_questions(
                db, conversation_id, question_ids
            )
        if target is None:
            target = await message_repo.get_last_assistant(db, conversation_id)
        if target is None:
            await save_assistant_message(conversation_id, text, False, None)
            return

        meta = dict(target.meta or {})
        # #10：同一份作答重复调讲评（前端重试 / 双标签页）不要重复追加
        if idempotency_key and idempotency_key in (meta.get("explain_keys") or []):
            return
        if idempotency_key:
            meta["explain_keys"] = [*(meta.get("explain_keys") or []), idempotency_key]
        if quiz_items:
            meta["quiz"] = [*(meta.get("quiz") or []), *quiz_items]
        if answered:
            meta["answers"] = [*(meta.get("answers") or []), *answered]
        meta["explain"] = (meta.get("explain") or "") + (
            "\n\n" if meta.get("explain") else ""
        ) + text
        target.meta = meta
        await db.commit()
