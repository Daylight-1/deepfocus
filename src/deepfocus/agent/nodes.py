import json
from datetime import datetime

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from typing import Literal
from langgraph.types import Command
from langgraph.runtime import Runtime
from deepfocus.agent.context import AgentContext
from deepfocus.agent.llm import get_chat_model
from deepfocus.agent.prompts import NO_RAG_PROMPT, RAG_PROMPT, SYSTEM_PROMPT, AGENT_PROMPT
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

def dispatch(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["chat_model", "plan_model"]]:
    ctx = runtime.context
    if ctx is None or ctx.toolbox is None:
        raise RuntimeError("AgentContext.toolbox 未注入：调用方漏传 context=")
    reset = {"tool_rounds": 0, "cited_chunks": [], "revision_round": 0}
    # 引用编号也要每轮清零：上一轮的 [3] 不能和这一轮的 [3] 指向不同资料
    reset_cites = getattr(ctx.toolbox, "reset_cites", None)
    if callable(reset_cites):
        reset_cites()
    goto = "plan_model" if state.get("mode") == "plan" else "chat_model"
    return Command(update=reset, goto=goto)

async def _model_step(state: ChatState, runtime: Runtime[AgentContext], system: str) -> Command:
    # BYOK：用户自己配了 Key 就用他的模型实例；没配才回落到服务端默认
    model = runtime.context.llm or get_chat_model()
    if runtime.context.tool_mode:
        # 形状不变，只换工具集：现在两种模式都挂全量（写工具走确认卡 + resume）
        model = model.bind_tools(ALL_TOOLS)
    ai = await model.ainvoke([SystemMessage(content=system), *state["messages"]])
    return Command(update={"messages": [ai]}, goto="tools" if ai.tool_calls else END)


async def chat_model(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["tools", "__end__"]]:
    return await _model_step(state, runtime, _chat_system(state, runtime.context))


async def plan_model(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["tools", "__end__"]]:
    # P1 先复用同一套 prompt；P3 再写 PLAN_PROMPT（排计划的规矩很多，别现在混进来）
    return await _model_step(state, runtime, _chat_system(state, runtime.context))

def approval(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["tools"]]:
    # 确认已经落在工具层（save_plan / delete_plan 各自 interrupt）。
    # ⚠️ 这里再拦一次 = 用户被问两遍。要上收成"全图唯一中断点"时再改这里（AGENT.md D10）。
    return Command(goto="tools")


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


def after_tools(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["chat_model", "plan_model", "fallback"]]:
    rounds = state.get("tool_rounds", 0) + 1
    before = state.get("cited_chunks") or []
    cited = _merge_cited(before, _current_turn(state["messages"]))
    update = {"tool_rounds": rounds, "cited_chunks": cited}
    back = "plan_model" if state.get("mode") == "plan" else "chat_model"

    if state["remaining_steps"] <= 2:          # 安全闸
        return Command(update=update, goto="fallback")
    if rounds >= MAX_TOOL_ROUNDS:              # 产品闸（4 轮）
        return Command(update=update, goto="fallback")
    if len(cited) > len(before):
        runtime.stream_writer({"type": "sources", "items": cited})   # 引用先于正文到达
    return Command(update=update, goto=back)

def fallback(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["__end__"]]:
    return Command(update={"messages": [AIMessage(content=FALLBACK_TEXT)]}, goto=END)