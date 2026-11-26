"""Agent 工具层：三态 + **人工确认策略**（不连库、不调模型）。

策略（2026-11-25 用户定）：
    只读工具（search_notes / fetch_chunk_context / get_study_stats / list_spaces / list_plans）**不打扰用户**；
    改数据（`save_plan`）和删数据（`delete_plan`）**必须** `interrupt` 硬停，拒绝返 `status=denied` + `USER_CANCELLED`。

为什么用真 ToolNode 跑：`interrupt` 只有在图里才有语义（需要 checkpointer），直接调函数是测不出来的。
这里用最小的 `START → tools → END` 图，只验工具层，不涉及生产图（那条另算）。
"""

import json

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command

from deepfocus.agent.context import AgentContext
from deepfocus.agent.tools import ALL_TOOLS

WEEK_START = "2026-11-23"  # 周一
DAYS = [
    {
        "date": "2026-11-23",
        "dow": "周一",
        "items": [{"subject": "LangGraph", "minutes": 90, "reason": "中断章掌握一般，补一次"}],
    }
]


class FakeToolBox:
    """只记录"被调了几次"和"拿到的 thread_id"，不碰数据库。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.last_thread_id: str | None = "未调用"

    async def save_plan(self, week_start, days, note="", thread_id=None):
        self.calls.append(("save_plan", week_start))
        self.last_thread_id = thread_id
        return {"status": "ok", "plan_id": 7, "superseded": 1}

    async def delete_plan(self, plan_id):
        self.calls.append(("delete_plan", plan_id))
        return {"status": "ok", "deleted": plan_id}

    async def list_plans(self, limit=5):
        self.calls.append(("list_plans", limit))
        return {"status": "empty", "plans": []}

    async def list_spaces(self):
        self.calls.append(("list_spaces", None))
        return {"status": "ok", "spaces": [{"name": "大模型与RAG"}], "notes_total": 82}


def _graph():
    builder = StateGraph(MessagesState)
    builder.add_node("tools", ToolNode(ALL_TOOLS))
    builder.add_edge(START, "tools")
    builder.add_edge("tools", END)
    return builder.compile(checkpointer=InMemorySaver())


def _ai(tool: str, args: dict) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": tool, "args": args, "id": "call-1", "type": "tool_call"}])


async def _run_until_pause(g, ctx, ai, thread_id):
    """跑到停（可能是 END，也可能是 interrupt），返回 interrupt 载荷（没中断则 None）。"""
    cfg = {"configurable": {"thread_id": thread_id}}
    payload = None
    async for chunk in g.astream({"messages": [ai]}, cfg, context=ctx, stream_mode="updates"):
        if "__interrupt__" in chunk:
            payload = chunk["__interrupt__"][0].value
    return cfg, payload


def _last_tool_payload(state) -> dict:
    for msg in reversed(state["messages"]):
        if isinstance(msg, ToolMessage):
            return json.loads(msg.content)
    raise AssertionError("这一轮没有 ToolMessage")


async def _resume(g, cfg, ctx, answer):
    return await g.ainvoke(Command(resume=answer), cfg, context=ctx)


# ---------------------------------------------------------------- 只读：不该打扰用户
async def test_readonly_tool_never_interrupts():
    box = FakeToolBox()
    g = _graph()
    _, payload = await _run_until_pause(g, AgentContext(user_id=1, toolbox=box), _ai("list_spaces", {}), "ro-1")

    assert payload is None, f"只读工具不该中断，却拿到 {payload}"
    assert [c[0] for c in box.calls] == ["list_spaces"]


async def test_list_plans_readonly():
    box = FakeToolBox()
    g = _graph()
    _, payload = await _run_until_pause(g, AgentContext(user_id=1, toolbox=box), _ai("list_plans", {"limit": 3}), "ro-2")

    assert payload is None
    assert [c[0] for c in box.calls] == ["list_plans"]


# ---------------------------------------------------------------- 写：必须确认
async def test_save_plan_waits_for_confirmation():
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, payload = await _run_until_pause(g, ctx, _ai("save_plan", {"week_start": WEEK_START, "days": DAYS}), "wr-1")

    assert payload is not None, "save_plan 必须先停等人确认"
    assert payload["action"] == "save_plan"
    assert payload["draft"]["week_start"] == WEEK_START
    assert payload["draft"]["days"][0]["items"][0]["subject"] == "LangGraph"
    assert box.calls == [], "确认之前一行都不许写"

    state = await _resume(g, cfg, ctx, True)
    assert _last_tool_payload(state)["status"] == "ok"
    assert box.calls == [("save_plan", WEEK_START)]


async def test_save_plan_rejected_writes_nothing():
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"week_start": WEEK_START, "days": DAYS}), "wr-2")

    state = await _resume(g, cfg, ctx, False)
    body = _last_tool_payload(state)
    assert body["status"] == "denied"
    assert body["error"]["code"] == "USER_CANCELLED"
    assert box.calls == []


async def test_save_plan_reject_with_reason_reaches_model():
    """确认卡传 {"decision":"reject","message":…}：理由要进 denied 的 error.message，
    模型才知道该怎么改（只传 False 它只会原样再排一遍）。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"week_start": WEEK_START, "days": DAYS}), "wr-3")

    state = await _resume(g, cfg, ctx, {"decision": "reject", "message": "周三别排，我最累"})
    body = _last_tool_payload(state)
    assert body["status"] == "denied"
    assert body["error"]["code"] == "USER_CANCELLED"
    assert "周三别排" in body["error"]["message"], f"理由没带回给模型：{body}"
    assert box.calls == []


async def test_structured_approve_writes():
    """确认卡通 approve 时同样要落库（不是只有 True 才认）。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"week_start": WEEK_START, "days": DAYS}), "wr-4")

    state = await _resume(g, cfg, ctx, {"decision": "approve"})
    assert _last_tool_payload(state)["status"] == "ok"
    assert box.calls == [("save_plan", WEEK_START)]


async def test_save_plan_records_thread_id_from_config():
    """`thread_id` 从 runtime.config 取，不进工具 schema（模型填了也没用）。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(
        g, ctx, _ai("save_plan", {"week_start": WEEK_START, "days": DAYS}), "conv-42"
    )

    await _resume(g, cfg, ctx, True)
    assert box.last_thread_id == "conv-42"


def test_thread_id_extraction_is_defensive():
    """取不到 thread_id 不能炸（前端直接调 CRUD 那条路没有会话）。"""
    from types import SimpleNamespace

    from deepfocus.agent.tools.plan import _thread_id_from

    assert _thread_id_from(SimpleNamespace(config={"configurable": {"thread_id": 42}})) == "42"
    assert _thread_id_from(SimpleNamespace(config={"configurable": {}})) is None
    assert _thread_id_from(SimpleNamespace(config=None)) is None
    assert _thread_id_from(SimpleNamespace()) is None


# ---------------------------------------------------------------- 删：必须确认（原样保留）
async def test_delete_plan_waits_for_confirmation():
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, payload = await _run_until_pause(g, ctx, _ai("delete_plan", {"plan_id": 7}), "del-1")

    assert payload is not None
    assert payload["action"] == "delete_plan"
    assert box.calls == []

    state = await _resume(g, cfg, ctx, True)
    assert _last_tool_payload(state)["deleted"] == 7
    assert box.calls == [("delete_plan", 7)]


async def test_delete_plan_rejected_writes_nothing():
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(g, ctx, _ai("delete_plan", {"plan_id": 7}), "del-2")

    state = await _resume(g, cfg, ctx, False)
    body = _last_tool_payload(state)
    assert body["status"] == "denied"
    assert body["error"]["code"] == "USER_CANCELLED"
    assert box.calls == []