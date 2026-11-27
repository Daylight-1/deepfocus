import json
from datetime import datetime
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from typing import Literal
from langgraph.types import Command
from langgraph.runtime import Runtime
from deepfocus.agent.context import AgentContext
from deepfocus.agent.llm import get_chat_model
from deepfocus.agent.prompts import NO_RAG_PROMPT, RAG_PROMPT, SYSTEM_PROMPT, AGENT_PROMPT, REACT_SYSTEM_PROMPT, \
    FINAL_SYSTEM
from deepfocus.agent.react.schema import FinalStep
from deepfocus.agent.react.step import next_step
from deepfocus.agent.state import ChatState
from deepfocus.agent.tools import ALL_TOOLS
from langgraph.graph import END


MAX_TOOL_ROUNDS = 4
CITE_TOOLS = {"search_notes", "fetch_chunk_context"}  # 两级检索的块都要进引用列表（P2，2026-11-26）
FALLBACK_TEXT = "这一轮我查得有点多，先把已经确认的部分给你；想让我换个方向再查，直接说。"  # 要能独立成话

# ⭐ 工具集：chat 和 plan 都挂全量（2026-11-26 改）。
#   以前 chat 只挂只读工具，是因为"写工具会 interrupt、而聊天接口没有 resume 入口"，
#   中断没人回应时会留下孤立 tool_calls → 下次模型调用 400。
#   现在有了 `POST /conversations/{id}/resume`，写/删都能在聊天里走"确认卡"，
#   所以放开；兜底见 conversation_service._settle_pending（新消息进来先收尾悬挂中断）。


def _today_line() -> str:
    """把今天的日期写进系统提示。

    为什么必须显式给：模型没有时钟。之前它排计划写了「8-26」这种日期 —— 今天明明是 11-26，
    它凭空编了一个，计划和统计全对不上。
    """
    now = datetime.now()
    weekday = "一二三四五六日"[now.weekday()]
    return f"【今天】{now:%Y-%m-%d}（周{weekday}）"


def _chat_system(state: ChatState, ctx: AgentContext) -> str:
    # 记忆块由 service 层编好（agent/ 不碰 DB）；有就放在最前面，让模型先看到"已知事实"
    memo = (ctx.memory_block or "").strip()
    today = _today_line()
    prefix = f"{today}\n\n{memo}\n\n" if memo else f"{today}\n\n"
    if ctx.tool_mode:
        return f"{prefix}{SYSTEM_PROMPT}\n\n{AGENT_PROMPT}"
    chunks = state.get("retrieved") or []
    if not chunks:
        return f"{SYSTEM_PROMPT}\n\n{NO_RAG_PROMPT}"
    context = "\n\n".join(
        f"[{i}] 《{c['source_name'].split('/')[-1]}》{c['heading']}\n{c['content']}"
        for i, c in enumerate(chunks, 1)
    )
    return f"{SYSTEM_PROMPT}\n\n{RAG_PROMPT.format(context=context)}"

def dispatch(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["chat_model"]]:
    """入口：校验上下文、清零本轮计数，然后去调模型。

    2026-11-27 简化：原来按 `state.mode` 分流到 chat_model / plan_model，
    但 mode 在全仓只有一处写死 "chat"，plan 分支从未执行过 → 分支和节点一起删掉
    （"计划"是模型调 save_plan 工具 + 确认卡，不是一种模式）。
    """
    ctx = runtime.context
    if ctx is None or ctx.toolbox is None:
        raise RuntimeError("AgentContext.toolbox 未注入：调用方漏传 context=")
    reset = {"tool_rounds": 0, "cited_chunks": []}
    # 引用编号也要每轮清零：上一轮的 [3] 不能和这一轮的 [3] 指向不同资料
    reset_cites = getattr(ctx.toolbox, "reset_cites", None)
    if callable(reset_cites):
        reset_cites()
    return Command(update=reset, goto="chat_model")

async def _stream_final(model, system: str, messages: list, outline: str) -> str:
    """收工时再调一次普通模型，让它把要点写成正文（token 会被 messages 模式捕获）。

    ⚠️ 这次调用**不要** bind_tools、**不要**结构化 —— 我们要的就是正文 text 流。
    """
    parts: list[str] = []
    async for ch in model.astream([SystemMessage(content=FINAL_SYSTEM.format(outline=outline)), *messages]):
        if isinstance(ch.content, str) and ch.content:
            parts.append(ch.content)
    return "".join(parts) or outline      # 空流兜底：宁可返回要点，也不给用户空白

def _emit_thought(runtime: Runtime[AgentContext], text: str, step_no: int) -> None:
    """把这一步的思考推给前端（走 custom 事件通道，和 `sources` 同一条路）。

    只推不存：thought 的持久化靠 messages（content=thought），trace 另说。
    """
    writer = getattr(runtime, "stream_writer", None)
    if callable(writer):
        writer({"type": "thought", "text": text, "step": step_no})


async def _model_step(state: ChatState, runtime: Runtime[AgentContext], system: str) -> Command:
    model = runtime.context.llm or get_chat_model()

    # —— 新路径：结构化一步（动作 or 收工）——
    if runtime.context.tool_mode:
        step = await next_step(model, system, state["messages"])
        # ⚠️ 要在分叉之前推：最后那步"为什么可以回答了"也要让用户看见
        _emit_thought(runtime, step.thought, state.get("tool_rounds", 0) + 1)

        if isinstance(step, FinalStep):
            # 收工：再用一次流式调用写正文（要点锁结论，token 由 messages 模式推给前端）
            text = await _stream_final(model, _react_system(state, runtime.context),
                                       state["messages"], step.answer)
            return Command(update={"messages": [AIMessage(content=text)]}, goto=END)

        # 动作：合成一条带 tool_calls 的 AI 消息 —— 下游（ToolNode/确认卡/引用/留痕）全不改
        ai = AIMessage(
            content=step.thought,  # ⚠️ 让下一轮"记得自己为什么这么做"
            tool_calls=[{
                "name": step.tool,
                "args": step.args,
                "id": uuid4().hex,  # ⚠️ 必须与随后 ToolMessage 的 tool_call_id 一致
                "type": "tool_call",
            }],
        )
        return Command(update={"messages": [ai]}, goto="tools")

    # —— 旧路径：RAG_PREPASS=1 的对照链路，保持原样 ——
    ai = await model.ainvoke([SystemMessage(content=system), *state["messages"]])
    return Command(update={"messages": [ai]}, goto="tools" if ai.tool_calls else END)

async def chat_model(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["tools", "__end__"]]:
    system = _react_system(state, runtime.context) if runtime.context.tool_mode else _chat_system(state, runtime.context)
    return await _model_step(state, runtime, system)


def _current_turn(messages: list) -> list:
    """只取"本轮"的消息（最后一条 HumanMessage 之后）。

    为什么要切：`state["messages"]` 是跨轮累积的（checkpoint 一直活着），而 `dispatch` 每轮都会把
    `cited_chunks` 清零。如果拿全部 messages 去收引用，上一轮 ToolMessage 里的块会被重新捞回来 ——
    实测第 2 轮 `cited = [11, 12]`（期望只有本轮那一块），前端就会显示上一轮的引用。
    """
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i + 1:]
    return messages


def _merge_cited(existing: list[dict], messages: list) -> list[dict]:
    seen = {c["chunk_id"] for c in existing}
    out = list(existing)
    for msg in messages:
        if not isinstance(msg, ToolMessage) or msg.name not in CITE_TOOLS:
            continue
        if not isinstance(msg.content, str):
            continue
        try:
            body = json.loads(msg.content)
        except json.JSONDecodeError:
            continue
        if body.get("status") != "ok":
            continue
        for c in body.get("chunks") or []:
            cid = c.get("chunk_id")
            if cid is None or cid in seen:
                continue
            seen.add(cid)
            out.append({
                "chunk_id": cid,
                # cite：模型正文里的 [n] 靠它对应到这条资料（工具分配的本轮唯一编号）
                "cite": c.get("cite"),
                "source_name": c.get("source_name") or "",
                "heading": c.get("heading") or "",
                "score": round(float(c.get("score") or 0.0), 4),
                "content": c.get("content") or "",
                "backfilled": bool(c.get("backfilled")),
            })
    # 按 cite 排序：并发调工具时返回顺序不定，编号顺序才是模型看到/引用的顺序
    out.sort(key=lambda x: (x.get("cite") is None, x.get("cite") or 0))
    return out


def after_tools(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["chat_model", "fallback"]]:
    rounds = state.get("tool_rounds", 0) + 1
    before = state.get("cited_chunks") or []
    cited = _merge_cited(before, _current_turn(state["messages"]))
    update = {"tool_rounds": rounds, "cited_chunks": cited}

    if state["remaining_steps"] <= 2:          # 安全闸
        return Command(update=update, goto="fallback")
    if rounds >= MAX_TOOL_ROUNDS:              # 产品闸（4 轮）
        return Command(update=update, goto="fallback")
    if len(cited) > len(before):
        runtime.stream_writer({"type": "sources", "items": cited})   # 引用先于正文到达
    return Command(update=update, goto="chat_model")

def fallback(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["__end__"]]:
    return Command(update={"messages": [AIMessage(content=FALLBACK_TEXT)]}, goto=END)

def _tool_catalog() -> str:
    """把工具清单压成模型能读的文本。

    从 ALL_TOOLS 生成，**不手写第二份** —— 手写必漂（我们刚因为"文档写 7 个、实际 10 个"吃过亏）。

    ⚠️ 用 `t.args`（LangChain 已经给好的 JSON-schema 片段），**不要**用
    `t.args_schema.model_json_schema()`：工具声明里带 `ToolRuntime` 注入参数，
    自己生成 schema 会抛 `PydanticInvalidForJsonSchema: CallableSchema`（2026-11-27 踩过）。
    """
    lines = []
    for t in ALL_TOOLS:
        props = t.args or {}
        params = ", ".join(
            f"{k}: {v.get('type', 'any')}"
            + (f" = {v['default']!r}" if "default" in v else "")
            for k, v in props.items()
        )
        desc = (t.description or "").strip().splitlines()[0] if t.description else ""
        lines.append(f"- {t.name}({params})  {desc}")
    return "\n".join(lines)

def _react_system(state: ChatState, ctx: AgentContext) -> str:
    """ReAct 模式的系统提示：今天 + 记忆 + 规则 + 工具清单。"""
    parts = [
        _today_line(),
        (ctx.memory_block or "").strip(),
        REACT_SYSTEM_PROMPT,
        "可用工具：\n" + _tool_catalog(),
    ]
    return "\n\n".join(p for p in parts if p)