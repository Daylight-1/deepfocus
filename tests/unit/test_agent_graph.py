"""图层面的行为（不连库、不调模型）：cited 只收本轮、工具集按 mode 分、同批工具串行。

这几个 bug 都是"看起来对、跑起来错"的类型，所以用 build_graph 真跑图来钉：
  1. `cited_chunks` 跨轮串（`dispatch` 清零了 state，但 `messages` 是跨轮累积的）；
  2. 聊天模式误挂写工具（会 interrupt，而聊天接口没有 resume 入口）；
  3. 同批工具并发用同一个 AsyncSession（ToolNode 默认 gather），线上报
     "concurrent operations are not permitted"。
"""

import asyncio

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

import deepfocus.agent.nodes as nodes
from deepfocus.agent.context import AgentContext
from deepfocus.agent.graph import build_graph
from deepfocus.services.agent.toolbox import ToolBox

QUEUE: list[AIMessage] = []
BOUND: list[list[str]] = []
CHUNK = {"n": 10}


class StubModel:
    def bind_tools(self, tools, **kwargs):
        BOUND.append([t.name for t in tools])
        return self

    async def ainvoke(self, msgs):
        return QUEUE.pop(0)


class FakeToolBox:
    async def search_notes(self, query, top_k=6):
        CHUNK["n"] += 1
        cid = CHUNK["n"]
        return {
            "status": "ok",
            "count": 1,
            "chunks": [{"chunk_id": cid, "cite": cid - 10, "source_name": f"note{cid}.md",
                        "heading": "h", "score": 0.9, "content": "正文"}],
        }

    async def fetch_chunk_context(self, chunk_id, window=1):
        """二级检索返回的块：带 source_name + score=0.0 + backfilled=True（P2 之后工具的真形状）。"""
        return {
            "status": "ok",
            "chunk_id": chunk_id,
            "count": 1,
            "chunks": [{"chunk_id": 99, "cite": 9, "source_name": "note99.md", "heading": "h",
                        "score": 0.0, "backfilled": True, "content": "相邻段落"}],
        }

    async def get_study_stats(self, days=28):
        return {"status": "ok", "total_minutes": 0}

    async def list_spaces(self):
        return {"status": "ok", "spaces": []}

    async def save_plan(self, *a, **kw):
        return {"status": "ok"}

    async def list_plans(self, limit=5):
        return {"status": "empty", "plans": []}

    async def delete_plan(self, plan_id):
        return {"status": "ok"}


def _tool_call(name: str = "search_notes", args: dict | None = None) -> AIMessage:
    if args is None:
        args = {"chunk_id": 11} if name == "fetch_chunk_context" else {"query": "q"}
    return AIMessage(content="", tool_calls=[
        {"name": name, "args": args, "id": f"c-{name}", "type": "tool_call"}])


def _ctx(tool_mode: bool = True) -> AgentContext:
    return AgentContext(user_id=1, toolbox=FakeToolBox(), tool_mode=tool_mode)


CFG = {"configurable": {"thread_id": "t"}, "recursion_limit": 22}


def _turn(content: str, mode: str = "chat") -> dict:
    return {"messages": [HumanMessage(content=content)], "mode": mode}


def setup_function() -> None:
    QUEUE.clear()
    BOUND.clear()
    CHUNK["n"] = 10
    nodes.get_chat_model = lambda: StubModel()


async def test_cited_chunks_only_current_turn():
    """第二轮只该有本轮的块，不能把上一轮 ToolMessage 里的块捞回来。"""
    g = build_graph(InMemorySaver())

    QUEUE.extend([_tool_call(), AIMessage(content="第一轮答案")])
    out1 = await g.ainvoke(_turn("第一问"), CFG, context=_ctx())
    assert [c["chunk_id"] for c in out1["cited_chunks"]] == [11]

    cfg2 = {"configurable": {"thread_id": "t"}, "recursion_limit": 22}
    QUEUE.extend([_tool_call(), AIMessage(content="第二轮答案")])
    out2 = await g.ainvoke(_turn("第二问"), cfg2, context=_ctx())

    assert [c["chunk_id"] for c in out2["cited_chunks"]] == [12], (
        f"第二轮的引用里混进了上一轮的块：{out2['cited_chunks']}"
    )


async def test_fetch_chunk_context_also_counts_as_citation():
    """二级检索展开的片段也要进引用列表，并带上 backfilled + score=0.0（P2）。"""
    g = build_graph(InMemorySaver())

    QUEUE.extend([_tool_call("fetch_chunk_context"), AIMessage(content="展开后回答")])
    out = await g.ainvoke(_turn("那段展开看看"), CFG, context=_ctx())

    cited = out["cited_chunks"]
    assert [c["chunk_id"] for c in cited] == [99], f"展开块没进引用：{cited}"
    assert cited[0]["source_name"] == "note99.md", f"缺文件名前端就没法显示卡片：{cited[0]}"
    assert cited[0]["score"] == 0.0, "展开块必须是 0.0，None 会让前端 round() 打断流"
    assert cited[0]["backfilled"] is True, "缺这个前端不会标「同节补充」"
    assert cited[0]["cite"] == 9, "cite 必须透传到 cited_chunks，正文里的 [9] 才点得开"


async def test_both_modes_bind_all_tools():
    """chat 和 plan 现在都挂全量（写工具走确认卡 + resume，不再靠"不挂"来防孤立 tool_calls）。"""
    g = build_graph(InMemorySaver())

    QUEUE.append(AIMessage(content="聊天回答"))
    await g.ainvoke(_turn("你好"), CFG, context=_ctx())

    QUEUE.append(AIMessage(content="计划回答"))
    await g.ainvoke(
        _turn("做个计划", mode="plan"),
        {"configurable": {"thread_id": "t"}, "recursion_limit": 22},
        context=_ctx(),
    )

    all_tools = {t.name for t in nodes.ALL_TOOLS}
    assert set(BOUND[0]) == all_tools, f"chat 应该挂全量：{BOUND[0]}"
    assert set(BOUND[1]) == all_tools, f"plan 应该挂全量：{BOUND[1]}"
# ---------------------------------------------------------------- session：每次调用各开一个
async def test_each_tool_call_opens_its_own_session():
    """工具箱改成"每次调用一个 session"：并发两次 → 两个不同对象、工厂被调两次。

    为什么必须这样：ToolNode 会用 gather 并发调同一批工具，共用一个 AsyncSession
    会报 `concurrent operations are not permitted`（2026-11-26 真机踩过，
    两个工具被包成 degraded，用户看到"数据库连接异常"）。
    """
    opened: list[object] = []

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    def factory():
        s = FakeSession()
        opened.append(s)
        return s

    box = ToolBox(factory, user_id=1)

    async def one():
        async with box._session() as db:
            await asyncio.sleep(0.01)   # 故意让两个调用重叠
            return db

    a, b = await asyncio.gather(one(), one())

    assert a is not b, "两个并发调用拿到了同一个 session"
    assert len(opened) == 2, "工厂应该被调用两次（一次调用一个 session）"


def test_toolbox_does_not_keep_a_session():
    """构造之后、调用之前，工具箱里不该握着任何 session（否则等于请求级共享）。"""
    box = ToolBox(lambda: None, user_id=1)
    assert not hasattr(box, "_db"), "ToolBox 还留着 _db，说明没改干净"