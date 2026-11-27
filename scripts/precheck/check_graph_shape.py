"""图形状 precheck：确认 `docs/AGENT.md` §5 依赖的 16 条 langgraph 语义没被版本升级改掉。

⚠️ 本脚本**故意不和 `deepfocus/agent` 共享代码**：它验的是"框架语义"，不是"我们的实现"。
   真图写错了不该让这里跟着变红；框架升级改了语义，这里必须先红。

⚠️ 2026-11-27 备注：脚本内部镜像的那张图是 **11-25 的设计形状（7 节点，含 `plan_model` / `approval`）**，
   而真实图已经删成 **5 节点**（见 `docs/ARCH.md` §11.4）。这里暂时保留旧形状是因为
   A7/A8 两条断言正好在验"按 mode 分流 / 同 thread 两种 mode 不串"这类语义 —— 它们现在
   对产品无用（产品只剩一种模式），但仍能验证框架行为。**等下次重构 precheck 时再一起收敛**。
   别拿它当"我们的图长这样"的证据；要看作图请跑：
       .venv/Scripts/python.exe -c "from deepfocus.agent.graph import build_graph; print(build_graph(None).get_graph().draw_mermaid())"

用法：
    .venv/Scripts/python.exe scripts/precheck/check_graph_shape.py

覆盖（对应 AGENT.md §5 各小节）：
    A1/A2  Command 路由 + 工具回环              §5.1 / §5.3
    A2b    cited 去重收集                       §5.3 after_tools
    A3     预算耗尽走 fallback，不抛递归异常    §5.5
    A4a/b  工具内 interrupt 冒泡 / 带 context 恢复 §5.6
    A5     resume 不带 context 会炸（已知坑）   §5.6
    A6     返回注解里的错目标在编译期报错        §5.4
    A7     多模式 stream 可用                   §5.7
    A8     同一 thread 两种 mode 不串            §5.2
    A9     流后 aget_state 能拿 cited           §5.7 兜底
    A10    漏 context_schema 会静默丢弃 context §5.8
    A11    工具返回 dict 在 ToolMessage 里的形态 §5.3
    A12    工具内 interrupt 恢复会重跑同批工具   §5.6 ⚠️ 关键
    A13    节点可推 custom 事件（sources 先到）  §5.7
    A14    节点可注入 runtime.context/writer    §5.3 dispatch
"""

from __future__ import annotations

import asyncio
import json
import operator
from typing import Annotated, Any, Literal

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.managed import RemainingSteps
from langgraph.prebuilt import ToolNode, ToolRuntime
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

RESULTS: list[tuple[str, bool, str]] = []
CALLS: dict[str, int] = {}
SCRIPT: list[AIMessage] = []


def check(tag: str, ok: bool, note: str = "") -> None:
    RESULTS.append((tag, ok, note))


# ---------------------------------------------------------------- 假工具（代表 READ 与 WRITE 两类）
@tool
async def fake_search(query: str, *, runtime: ToolRuntime[Any]) -> dict:
    """在笔记里检索（假）。"""
    if runtime.context is None or getattr(runtime.context, "toolbox", None) is None:
        raise AssertionError("CONTEXT_MISSING：工具里拿不到 context.toolbox")
    return {"status": "ok", "chunks": [{"chunk_id": 11, "source_name": "a.md", "heading": "h", "score": 0.9}]}


@tool
async def fake_delete(plan_id: int, *, runtime: ToolRuntime[Any]) -> dict:
    """删除计划（假，需确认）。"""
    approved = interrupt({"action": "delete_plan", "plan_id": plan_id, "question": "确认删除？"})
    if approved is not True:
        return {"status": "denied", "error": {"code": "USER_CANCELLED"}}
    assert runtime.context is not None, "CONTEXT_MISSING_AFTER_RESUME"
    return {"status": "ok", "deleted": plan_id}


@tool
async def fake_counted(q: str) -> dict:
    """计数工具（假，验恢复是否重跑）。"""
    CALLS["counted"] = CALLS.get("counted", 0) + 1
    return {"status": "ok", "n": CALLS["counted"]}


# ---------------------------------------------------------------- 状态（镜像 ChatState）
class GraphState(MessagesState):
    mode: str
    tool_rounds: int
    cited_chunks: Annotated[list[dict], operator.add]
    remaining_steps: RemainingSteps
    used_fallback: Annotated[bool, lambda a, b: a or b]


class Ctx:
    """镜像 AgentContext（toolbox 故意是裸 object：验的是"能取到"，不是类型）。"""

    def __init__(self) -> None:
        self.toolbox = object()
        self.tool_mode = True


# ---------------------------------------------------------------- 节点（镜像 §5.3 骨架）
def dispatch(state: GraphState) -> Command[Literal["chat_model", "plan_model"]]:
    goto = "plan_model" if state.get("mode") == "plan" else "chat_model"
    return Command(update={"tool_rounds": 0}, goto=goto)


async def _model_step(state: GraphState, system: str) -> Command:
    nxt = SCRIPT.pop(0) if SCRIPT else AIMessage(content="done")
    if nxt.content:
        nxt.content = f"[{system}] {nxt.content}"
    if nxt.tool_calls:
        return Command(update={"messages": [nxt]}, goto="tools")
    return Command(update={"messages": [nxt]}, goto=END)


async def chat_model(state: GraphState) -> Command[Literal["tools", "__end__"]]:
    return await _model_step(state, "chat")


async def plan_model(state: GraphState) -> Command[Literal["tools", "__end__"]]:
    return await _model_step(state, "plan")


def after_tools(state: GraphState) -> Command[Literal["chat_model", "plan_model", "fallback"]]:
    rounds = state.get("tool_rounds", 0) + 1
    hits: list[dict] = []
    for msg in state["messages"]:
        if isinstance(msg, ToolMessage) and msg.name == "fake_search" and msg.content:
            hits.append({"chunk_id": json.loads(msg.content)["chunks"][0]["chunk_id"]})
    update: dict[str, Any] = {"tool_rounds": rounds}
    if hits:
        update["cited_chunks"] = hits
    back = "plan_model" if state.get("mode") == "plan" else "chat_model"
    if state["remaining_steps"] <= 2 or rounds >= 4:
        return Command(update=update, goto="fallback")
    return Command(update=update, goto=back)


def fallback(state: GraphState) -> Command[Literal["__end__"]]:
    return Command(
        update={"messages": [AIMessage(content="这轮查得太多，先把已知的给你。")], "used_fallback": True},
        goto=END,
    )


def tools_node() -> ToolNode:
    return ToolNode([fake_search, fake_delete, fake_counted])


def build(checkpoint=None):
    builder = StateGraph(GraphState, context_schema=Any)
    builder.add_node("dispatch", dispatch)
    builder.add_node("chat_model", chat_model)
    builder.add_node("plan_model", plan_model)
    builder.add_node("tools", tools_node())
    builder.add_node("after_tools", after_tools)
    builder.add_node("fallback", fallback)
    builder.add_edge(START, "dispatch")
    builder.add_edge("tools", "after_tools")
    return builder.compile(checkpointer=checkpoint)


def ai_tool(name: str, args: dict, cid: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": cid, "type": "tool_call"}])


def init(content: str, mode: str = "chat") -> dict:
    return {"messages": [HumanMessage(content=content)], "mode": mode}


# ---------------------------------------------------------------- 断言
async def a1_a2() -> None:
    SCRIPT.clear()
    SCRIPT.extend([ai_tool("fake_search", {"query": "子图"}, "c1"), AIMessage(content="答案")])
    g = build(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t1"}}
    out = await g.ainvoke(init("子图怎么合并"), cfg, context=Ctx())
    check("A1 Command 路由 + A2 工具回环", out["tool_rounds"] == 1 and len(out["messages"]) == 4, f"rounds={out['tool_rounds']}")
    check("A2b cited 收集", len(out.get("cited_chunks") or []) == 1, f"cited={out.get('cited_chunks')}")


async def a3() -> None:
    SCRIPT.clear()
    SCRIPT.extend([ai_tool("fake_search", {"query": "x"}, f"c{i}") for i in range(8)])
    g = build(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t3"}, "recursion_limit": 22}
    try:
        out = await g.ainvoke(init("狂查"), cfg, context=Ctx())
        check("A3 预算耗尽走 fallback", out.get("used_fallback") is True, f"rounds={out['tool_rounds']}")
    except Exception as exc:  # noqa: BLE001
        check("A3 预算耗尽走 fallback", False, f"抛了 {type(exc).__name__}: {exc}")


async def a4_a5() -> None:
    SCRIPT.clear()
    SCRIPT.append(ai_tool("fake_delete", {"plan_id": 7}, "c1"))
    g = build(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t4"}}
    payload = None
    async for chunk in g.astream(init("删掉计划 7"), cfg, context=Ctx(), stream_mode="updates"):
        if "__interrupt__" in chunk:
            payload = chunk["__interrupt__"][0].value
    check("A4a 工具内 interrupt 能冒出 __interrupt__", payload is not None, f"payload={payload}")

    try:
        await g.ainvoke(Command(resume=True), cfg)
        check("A5 resume 不带 context 会炸", False, "居然没炸")
    except Exception as exc:  # noqa: BLE001
        check("A5 resume 不带 context 会炸", True, f"{type(exc).__name__}: {str(exc)[:60]}")

    out = await g.ainvoke(Command(resume=True), cfg, context=Ctx())
    deleted = any(isinstance(m, ToolMessage) and "deleted" in str(m.content) for m in out["messages"])
    check("A4b resume 带 context 能跑完", deleted, f"msgs={len(out['messages'])}")


async def a6() -> None:
    def bad(state) -> Command[Literal["chat_modell", "plan_model"]]:
        return Command(goto="chat_modell")

    builder = StateGraph(GraphState)
    builder.add_node("dispatch", bad)
    builder.add_edge(START, "dispatch")
    try:
        builder.compile()
        check("A6 注解里的错目标编译期报错", False, "编译过了")
    except ValueError as exc:
        check("A6 注解里的错目标编译期报错", "unknown node" in str(exc), str(exc)[:70])


async def a7() -> None:
    SCRIPT.clear()
    SCRIPT.extend([ai_tool("fake_search", {"query": "q"}, "c1"), AIMessage(content="好")])
    g = build(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t7"}}
    modes: set[str] = set()
    async for mode, _payload in g.astream(init("q"), cfg, context=Ctx(), stream_mode=["messages", "updates"]):
        modes.add(mode)
    check("A7 多模式 stream 可用", modes == {"messages", "updates"}, f"modes={sorted(modes)}")


async def a8() -> None:
    SCRIPT.clear()
    SCRIPT.extend([AIMessage(content="聊天答"), AIMessage(content="计划答")])
    g = build(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t8"}}
    await g.ainvoke(init("你好"), cfg, context=Ctx())
    out = await g.ainvoke(init("做个计划", mode="plan"), cfg, context=Ctx())
    last = [m for m in out["messages"] if isinstance(m, AIMessage) and m.content][-1]
    check("A8 同 thread 两种 mode 不串", last.content.startswith("[plan]"), f"last={last.content[:12]}")


async def a9() -> None:
    SCRIPT.clear()
    SCRIPT.extend([ai_tool("fake_search", {"query": "q"}, "c1"), AIMessage(content="好")])
    g = build(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t9"}}
    async for _ in g.astream(init("q"), cfg, context=Ctx(), stream_mode="messages"):
        pass
    snap = await g.aget_state(cfg)
    check("A9 流后 aget_state 能拿 cited", len(snap.values.get("cited_chunks") or []) == 1, f"{snap.values.get('cited_chunks')}")


async def a10() -> None:
    """编译时漏了 context_schema：不报错，context 被静默丢弃 —— 比报错更危险。"""

    def only(state) -> Command[Literal["__end__"]]:
        return Command(update={"messages": [AIMessage(content="ok")]}, goto=END)

    builder = StateGraph(GraphState)
    builder.add_node("only", only)
    builder.add_edge(START, "only")
    g = builder.compile()
    try:
        await g.ainvoke({"messages": [HumanMessage(content="x")], "mode": "chat"}, context=Ctx())
        check("A10 漏 context_schema 不报错（静默丢弃）", True, "编译能过，运行也不炸 → 只能靠入口断言兜")
    except Exception as exc:  # noqa: BLE001
        check("A10 漏 context_schema 不报错（静默丢弃）", False, f"{type(exc).__name__}: {exc}")


async def a11() -> None:
    SCRIPT.clear()
    SCRIPT.extend([ai_tool("fake_search", {"query": "q"}, "c1"), AIMessage(content="好")])
    g = build(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t11"}}
    out = await g.ainvoke(init("q"), cfg, context=Ctx())
    tm = [m for m in out["messages"] if isinstance(m, ToolMessage)][0]
    parsed = json.loads(tm.content) if isinstance(tm.content, str) else None
    check(
        "A11 工具 dict 返回可 json 解析",
        isinstance(parsed, dict) and parsed.get("status") == "ok" and tm.name == "fake_search",
        f"type={type(tm.content).__name__} name={tm.name}",
    )


async def a12() -> None:
    """同一批 tool_calls 里后一个工具 interrupt，恢复后前一个会重跑 —— 写工具必须幂等。"""
    CALLS.clear()
    SCRIPT.clear()
    SCRIPT.append(
        AIMessage(
            content="",
            tool_calls=[
                {"name": "fake_counted", "args": {"q": "a"}, "id": "c1", "type": "tool_call"},
                {"name": "fake_delete", "args": {"plan_id": 9}, "id": "c2", "type": "tool_call"},
            ],
        )
    )
    g = build(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t12"}}
    async for _ in g.astream(init("查+删"), cfg, context=Ctx(), stream_mode="updates"):
        pass
    before = CALLS.get("counted", 0)
    await g.ainvoke(Command(resume=True), cfg, context=Ctx())
    after = CALLS.get("counted", 0)
    check("A12 恢复会重跑同批已完成工具", after > before, f"{before} 次 → {after} 次（写工具必须幂等 / 中断挪到节点）")


async def a13() -> None:
    def emit(state) -> Command[Literal["__end__"]]:
        get_stream_writer()({"type": "sources", "items": [{"chunk_id": 1}]})
        return Command(update={"messages": [AIMessage(content="ok")]}, goto=END)

    builder = StateGraph(GraphState, context_schema=Any)
    builder.add_node("emit", emit)
    builder.add_edge(START, "emit")
    g = builder.compile()
    customs = []
    async for mode, payload in g.astream(init("x"), {"configurable": {"thread_id": "t13"}}, context=Ctx(),
                                         stream_mode=["messages", "custom"]):
        if mode == "custom":
            customs.append(payload)
    check("A13 节点可推 custom 事件", bool(customs) and customs[0]["type"] == "sources", f"{customs}")


async def a14() -> None:
    seen: dict[str, Any] = {}

    def node(state, runtime: Runtime[Ctx]) -> Command[Literal["__end__"]]:
        seen["ctx"] = runtime.context is not None
        seen["toolbox"] = getattr(runtime.context, "toolbox", None) is not None
        seen["writer"] = callable(runtime.stream_writer)
        runtime.stream_writer({"type": "probe"})
        return Command(update={"messages": [AIMessage(content="ok")]}, goto=END)

    builder = StateGraph(GraphState, context_schema=Ctx)
    builder.add_node("n", node)
    builder.add_edge(START, "n")
    g = builder.compile()
    got = [p async for _m, p in g.astream(init("x"), {"configurable": {"thread_id": "t14"}},
                                          context=Ctx(), stream_mode=["custom"])]
    check("A14 节点可注入 runtime.context/writer", all(seen.values()) and got == [{"type": "probe"}], f"{seen}")


async def a15() -> None:
    """静态边 + Command 混用：**编译不报错，两个目标都会跑**（§5.1 的警告不是危言耸听）。"""

    def a_node(state) -> Command[Literal["b_node"]]:
        return Command(update={"messages": [AIMessage(content="from a")]}, goto="b_node")

    def b_node(state):
        return {"messages": [AIMessage(content="from b")]}

    def c_node(state):
        return {"messages": [AIMessage(content="from c")]}

    builder = StateGraph(GraphState)
    builder.add_node("a_node", a_node)
    builder.add_node("b_node", b_node)
    builder.add_node("c_node", c_node)
    builder.add_edge(START, "a_node")
    builder.add_edge("a_node", "c_node")  # ← 故意和 Command(goto="b_node") 打架
    out = await builder.compile().ainvoke({"messages": [HumanMessage(content="x")], "mode": "chat"})
    seen = [m.content for m in out["messages"] if isinstance(m, AIMessage)]
    check("A15 静态边与 Command 混用两个分支都跑", "from b" in seen and "from c" in seen, f"both ran: {seen}")


async def main() -> None:
    for fn in (a1_a2, a3, a4_a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15):
        try:
            await fn()
        except Exception as exc:  # noqa: BLE001
            check(fn.__name__, False, f"用例自身炸了 {type(exc).__name__}: {exc}")

    width = max(len(t) for t, _, _ in RESULTS)
    for tag, ok, note in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {tag:<{width}}  |  {note}")
    bad = [t for t, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} passed")
    if bad:
        print("失败项：" + "、".join(bad))
        print("→ 先看 langgraph / langchain 版本是否变了（AGENT.md §5 是按 1.2.19 / 1.5.2 写的）")
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())