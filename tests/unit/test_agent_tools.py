"""Agent 工具层：三态 + **人工确认策略**（不连库、不调模型）。

策略（2026-11-25 用户定）：
    只读工具（search_notes / fetch_chunk_context / get_study_stats / list_spaces / list_plans）**不打扰用户**；
    改数据（`save_plan`）和删数据（`delete_plan`）**必须** `interrupt` 硬停，拒绝返 `status=denied` + `USER_CANCELLED`。

为什么用真 ToolNode 跑：`interrupt` 只有在图里才有语义（需要 checkpointer），直接调函数是测不出来的。
这里用最小的 `START → tools → END` 图，只验工具层，不涉及生产图（那条另算）。
"""

import json
from datetime import date, timedelta

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command

from deepfocus.agent.context import AgentContext
from deepfocus.agent.tools import ALL_TOOLS

WEEK_START = (date.today() + timedelta(days=1)).isoformat()  # 明天；避免跨天后变成“过去”
NEXT_DAY = (date.today() + timedelta(days=2)).isoformat()
DAYS = [
    {
        "date": WEEK_START,
        "dow": "周一",
        "items": [{"subject": "LangGraph", "minutes": 90, "reason": "中断章掌握一般，补一次"}],
    }
]


class FakeToolBox:
    """只记录"被调了几次"和"拿到的 thread_id"，不碰数据库。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.last_thread_id: str | None = "未调用"
        self.last_days: list[dict] | None = None

    async def save_plan(self, week_start, days, note="", thread_id=None):
        self.calls.append(("save_plan", week_start))
        self.last_thread_id = thread_id
        self.last_days = days
        return {"status": "ok", "plan_id": 7, "superseded": 1}

    async def delete_plan(self, plan_id):
        self.calls.append(("delete_plan", plan_id))
        return {"status": "ok", "deleted": plan_id}

    async def list_plans(self, limit=5):
        self.calls.append(("list_plans", limit))
        return {"status": "empty", "plans": []}

    async def list_notes(self, limit=20):
        self.calls.append(("list_notes", limit))
        return {"status": "ok", "count": 1, "notes": [{"title": "A", "chunks": 3}]}

    async def read_note(self, title, max_chars=6000):
        self.calls.append(("read_note", title))
        return {"status": "ok", "title": title, "chars": 12, "content": "正文内容"}

    async def note_meta(self, title):
        return {"exists": True, "chunks": 3, "chars": 120, "source_name": f"{title}.md"}

    async def resolve_subject(self, subject):
        return {"id": 18 if subject else None, "name": subject or None}

    async def write_note(self, title, content, subject=None, resolved=None):
        self.calls.append(("write_note", title, resolved))
        return {"status": "ok", "title": title, "subject": (resolved or {}).get("name"), "chunks": 2}

    async def delete_note(self, title):
        self.calls.append(("delete_note", title))
        return {"status": "ok", "deleted": True}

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
    cfg, payload = await _run_until_pause(g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": DAYS}), "wr-1")

    assert payload is not None, "save_plan 必须先停等人确认"
    assert payload["action"] == "save_plan"
    assert payload["draft"]["week_start"] == WEEK_START   # draft 仍用列名 week_start
    assert payload["draft"]["days"][0]["items"][0]["subject"] == "LangGraph"
    assert box.calls == [], "确认之前一行都不许写"

    state = await _resume(g, cfg, ctx, True)
    assert _last_tool_payload(state)["status"] == "ok"
    assert box.calls == [("save_plan", WEEK_START)]


async def test_save_plan_rejected_writes_nothing():
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": DAYS}), "wr-2")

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
    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": DAYS}), "wr-3")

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
    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": DAYS}), "wr-4")

    state = await _resume(g, cfg, ctx, {"decision": "approve"})
    assert _last_tool_payload(state)["status"] == "ok"
    assert box.calls == [("save_plan", WEEK_START)]


async def test_save_plan_edit_writes_user_edited_days():
    """`edit`：用户就地改条目后，按他给的那份落库 —— 不重新调模型、不重新排。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": DAYS}), "wr-5")

    edited = [
        {
            "date": WEEK_START,
            "dow": "周一",
            "items": [{"subject": "LangGraph", "minutes": 30, "reason": "用户压到 30 分钟"}],
        }
    ]
    state = await _resume(g, cfg, ctx, {"decision": "edit", "days": edited})

    assert _last_tool_payload(state)["status"] == "ok"
    assert box.calls == [("save_plan", WEEK_START)]
    assert box.last_days[0]["items"][0]["minutes"] == 30, f"用户改的分钟数没生效：{box.last_days}"


async def test_save_plan_edit_rejects_over_480_minutes():
    """`edit` 也要过校验：用户自己改超了 8 小时，一样要拒（不能因为"是人改的就放行"）。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": DAYS}), "wr-6")

    too_long = [
        {
            "date": WEEK_START,
            "dow": "周一",
            # 每项 200 分钟（单项上限 240）→ 3 项合计 600 > 480，卡在"单日合计"那道闸
            "items": [
                {"subject": "LangGraph", "minutes": 200, "reason": "改超了"},
                {"subject": "RAG", "minutes": 200, "reason": "改超了"},
                {"subject": "Agent", "minutes": 200, "reason": "改超了"},
            ],
        }
    ]
    state = await _resume(g, cfg, ctx, {"decision": "edit", "days": too_long})

    body = _last_tool_payload(state)
    assert body["status"] == "denied"
    assert "600" in body["error"]["message"], f"要把具体原因透出来，而不是只说格式错：{body}"
    assert box.calls == [], "超限就不该落库"


async def test_save_plan_edit_without_days_denied():
    """`edit` 但没带 days：拒绝并给出可读原因，不能让工具炸。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": DAYS}), "wr-7")

    state = await _resume(g, cfg, ctx, {"decision": "edit"})

    body = _last_tool_payload(state)
    assert body["status"] == "denied"
    assert box.calls == []


async def test_save_plan_rejects_empty_items():
    """空壳计划必须被拦（2026-11-28 真机踩到）：模型只把内容写在正文里，参数给 items=[]。

    不拦的后果：空计划落库并**覆盖同周旧计划**，用户看到"计划页是空的"（实际库里有一条空计划）。
    """
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    empty = [{"date": WEEK_START, "dow": "周一", "items": []}]

    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": empty}), "wr-8")
    body = _last_tool_payload(await _resume(g, cfg, ctx, {"decision": "approve"}))

    assert body["status"] == "denied"
    assert "空的" in body["error"]["message"] or "没有" in body["error"]["message"]
    assert box.calls == [], "空计划绝不能落库"


async def test_save_plan_rejects_partially_empty_days():
    """有一天是空的也要拦：要么排上，要么把那一天从 days 里去掉。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    days = DAYS + [{"date": NEXT_DAY, "dow": "周二", "items": []}]

    cfg, _ = await _run_until_pause(g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": days}), "wr-9")
    body = _last_tool_payload(await _resume(g, cfg, ctx, {"decision": "approve"}))

    assert body["status"] == "denied"
    assert NEXT_DAY in body["error"]["message"], f"要指出是哪一天空了：{body}"
    assert box.calls == []


async def test_list_notes_readonly():
    """清单是只读工具：不中断、不打扰用户。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, payload = await _run_until_pause(g, ctx, _ai("list_notes", {"limit": 5}), "n-1")

    assert payload is None, "只读工具不该中断"
    assert [c[0] for c in box.calls] == ["list_notes"]


async def test_read_note_readonly():
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    _, payload = await _run_until_pause(g, ctx, _ai("read_note", {"title": "A"}), "n-2")

    assert payload is None
    assert [c[0] for c in box.calls] == ["read_note"]


async def test_write_note_waits_for_confirmation():
    """写笔记必须先 interrupt；确认后才落库。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, payload = await _run_until_pause(
        g, ctx, _ai("write_note", {"title": "A", "content": "正文", "subject": "物理"}), "n-3"
    )

    assert payload is not None, "写笔记必须先停等人确认"
    assert payload["action"] == "write_note"
    assert payload["draft"]["title"] == "A"
    assert payload["draft"]["subject"] == "物理"
    assert box.calls == [], "没确认就不该写"

    state = await _resume(g, cfg, ctx, {"decision": "approve"})
    assert _last_tool_payload(state)["status"] == "ok"
    # 确认后必须把「确认那一刻解析到的科目 id」原样交给落库层，不能只传科目名
    assert box.calls == [("write_note", "A", {"id": 18, "name": "物理"})]


async def test_write_note_rejected_writes_nothing():
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(
        g, ctx, _ai("write_note", {"title": "A", "content": "正文"}), "n-4"
    )

    state = await _resume(g, cfg, ctx, {"decision": "reject", "message": "先别写"})
    body = _last_tool_payload(state)

    assert body["status"] == "denied"
    assert body["error"]["code"] == "USER_CANCELLED"
    assert box.calls == []


async def test_delete_note_waits_for_confirmation():
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, payload = await _run_until_pause(g, ctx, _ai("delete_note", {"title": "A"}), "n-5")

    assert payload is not None
    assert payload["action"] == "delete_note"
    assert box.calls == []

    state = await _resume(g, cfg, ctx, {"decision": "approve"})
    assert _last_tool_payload(state)["status"] == "ok"
    assert box.calls == [("delete_note", "A")]


async def test_delete_note_rejected_keeps_file():
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(g, ctx, _ai("delete_note", {"title": "A"}), "n-6")

    state = await _resume(g, cfg, ctx, {"decision": "reject"})
    assert _last_tool_payload(state)["status"] == "denied"
    assert box.calls == []


async def test_save_plan_records_thread_id_from_config():
    """`thread_id` 从 runtime.config 取，不进工具 schema（模型填了也没用）。"""
    box = FakeToolBox()
    g = _graph()
    ctx = AgentContext(user_id=1, toolbox=box)
    cfg, _ = await _run_until_pause(
        g, ctx, _ai("save_plan", {"start_date": WEEK_START, "days": DAYS}), "conv-42"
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


class _MissingSubjectSession:
    """模拟「科目在这一瞬间已经被删了」：get_by_id 查不到。"""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def scalar(self, *args, **kwargs):
        return None


async def test_write_note_rejects_subject_deleted_during_confirmation():
    """确认期间科目被删：落库层要抛 ToolArgsInvalid（转成 denied），不能靠 FK 报 500。"""
    from deepfocus.core.exceptions import ToolArgsInvalid
    from deepfocus.services.agent.toolbox.notes import NotesTools

    box = NotesTools(
        lambda: _MissingSubjectSession(), user_id=1, space_id=9, subject_id=18
    )
    with pytest.raises(ToolArgsInvalid, match="确认期间科目已被删除"):
        await box._resolve_fixed({"id": 18, "name": "物理"})