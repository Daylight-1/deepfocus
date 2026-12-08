"""技能在运行时的两条硬约束（不连库、不调真模型）。

  1. **白名单在决策层就生效**：模型选了技能外的工具 → 不进 `ToolNode`，走 `fallback`；
  2. **未知技能名不许静默回落**：`chat_stream` 要把它变成可见的 error 事件。

第 2 条为什么重要：如果未知技能静默按"没有技能"跑，用户会以为自己选了技能、
其实是全量工具在跑 —— 这种"看起来生效了"的失败比报错难查十倍。
"""

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

import deepfocus.agent.llm as llm_module
from deepfocus.agent.context import AgentContext
from deepfocus.agent.graph import build_graph
from deepfocus.agent.react.schema import ActionStep, FinalStep, StepEnvelope
from deepfocus.services import conversation_service as cs

QUEUE: list[ActionStep | FinalStep] = []
CALLED: dict[str, int] = {}


class _StructuredStub:
    """决策走队列；`dispatch` 抽任务合同时会**另外**要一次结构化输出，必须分流。

    ⚠️ 不分流会悄悄偷走队列第一项：任务里出现"排/计划"等词就会触发合同抽取，
    结果模型"看起来没调工具"，排查会以为白名单逻辑坏了（这里实测撞过一次）。
    """

    def __init__(self, schema):
        self.schema = schema

    async def ainvoke(self, messages):
        from deepfocus.agent.task import TaskSpecDraft

        if self.schema is TaskSpecDraft:
            return TaskSpecDraft(objective="排计划")
        return StepEnvelope(step=QUEUE.pop(0))


class StubModel:
    def with_structured_output(self, schema, **kwargs):
        return _StructuredStub(schema)

    async def astream(self, messages):
        from langchain_core.messages import AIMessageChunk

        yield AIMessageChunk(content="答案")

    async def ainvoke(self, msgs):
        return AIMessage(content="旧路径答案")


class FakeToolBox:
    """只记调用次数：技能测试关心的是"工具有没有被执行"，不是业务逻辑。"""

    async def get_study_stats(self, days=28):
        CALLED["get_study_stats"] = CALLED.get("get_study_stats", 0) + 1
        return {"status": "ok", "total_minutes": 0}

    async def list_spaces(self):
        CALLED["list_spaces"] = CALLED.get("list_spaces", 0) + 1
        return {"status": "ok", "spaces": []}

    async def write_note(self, *a, **kw):
        CALLED["write_note"] = CALLED.get("write_note", 0) + 1
        return {"status": "ok"}

    async def search_notes(self, query, top_k=6):
        CALLED["search_notes"] = CALLED.get("search_notes", 0) + 1
        return {"status": "empty"}


def _ctx() -> AgentContext:
    return AgentContext(user_id=1, toolbox=FakeToolBox())


def _turn(content: str, skill: str = "") -> dict:
    return {"messages": [HumanMessage(content=content)], "skill": skill}


CFG = {"configurable": {"thread_id": "skill-t"}, "recursion_limit": 22}


def setup_function() -> None:
    QUEUE.clear()
    CALLED.clear()
    llm_module.get_chat_model = lambda: StubModel()


async def test_skill_blocks_tool_outside_whitelist():
    """`study-plan` 不许写笔记：模型选了 write_note → 不执行，直接兜底。"""
    graph = build_graph(InMemorySaver())

    QUEUE.extend([ActionStep(thought="写一篇笔记", tool="write_note", args={"title": "t", "content": "c"})])
    out = await graph.ainvoke(_turn("记一下", skill="study-plan"), CFG, context=_ctx())

    assert CALLED.get("write_note") is None, "白名单外的工具被执行了"
    failures = " ".join(out.get("accept_failures") or [])
    assert "write_note" in failures and "study-plan" in failures, f"拒绝原因没写清：{failures}"
    assert "没有通过验收" in out["messages"][-1].content


async def test_skill_allows_listed_tool():
    """白名单内的工具照常执行（别把整条链拦死）。"""
    graph = build_graph(InMemorySaver())

    QUEUE.extend([
        ActionStep(thought="先看打卡", tool="get_study_stats", args={"days": 28}),
        FinalStep(thought="够了", answer="这周先补物理"),
    ])
    out = await graph.ainvoke(_turn("排计划", skill="study-plan"), CFG, context=_ctx())

    assert CALLED.get("get_study_stats") == 1, "白名单内的工具没执行"
    # 收工的要点进 final_outline（正文由 write_answer 用模型流式写，这里只看交接内容）
    assert "这周先补物理" in (out.get("final_outline") or "")


async def test_no_skill_keeps_full_toolset():
    """回归：不带技能时工具集不受影响（别把"有技能"的收窄逻辑漏到默认路径）。"""
    graph = build_graph(InMemorySaver())

    QUEUE.extend([
        ActionStep(thought="查笔记", tool="search_notes", args={"query": "子图"}),
        FinalStep(thought="够了", answer="没查到"),
    ])
    await graph.ainvoke(_turn("子图是什么"), CFG, context=_ctx())

    assert CALLED.get("search_notes") == 1


# ---------------------------------------------------------------- chat_stream 入口


class FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        pass

    async def rollback(self):
        pass

    async def execute(self, *args, **kwargs):
        class _Result:
            def scalar_one_or_none(self):
                return None

            def scalar(self):
                return None

            def all(self):
                return []

        return _Result()

    async def scalar(self, *args, **kwargs):
        return "skill-thread"


@pytest.fixture
def wired(monkeypatch):
    monkeypatch.setattr(cs.runtime, "graph", build_graph(InMemorySaver()))
    monkeypatch.setattr(cs, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(cs, "get_rag_settings", lambda: SimpleNamespace(prepass=False))
    llm_module.get_chat_model = lambda: StubModel()
    return cs


async def test_unknown_skill_is_error_event(wired):
    """未知技能 → 可见的 error 事件，且带错误码（前端能区分"本轮失败"和"技能不存在"）。"""
    events = [(k, d) async for k, d in wired.chat_stream(1, 1, "随便聊聊", "ghost-skill")]

    assert events and events[-1][0] == "error", f"应该有 error 事件：{events}"
    assert events[-1][1]["code"] == "SKILL_NOT_FOUND"
    assert "ghost-skill" in events[-1][1]["message"]


async def test_slash_prefix_triggers_skill(wired, monkeypatch):
    """正文以 `/study-plan` 开头也算加载技能（前端还没做选择器时的入口）。"""
    seen: list[str | None] = []
    real_get = wired.get_skill

    def spy(name):
        seen.append(name)
        return real_get(name)

    monkeypatch.setattr(wired, "get_skill", spy)
    QUEUE.extend([FinalStep(thought="够了", answer="好")])

    async for _ in wired.chat_stream(1, 1, "/study-plan 帮我排这周"):
        pass

    assert seen == ["study-plan"], f"没解析出技能名：{seen}"


async def test_skill_event_arrives_before_any_content(wired):
    """技能事件要最先到（前端靠它立刻标出"这轮用了什么"），且在正文之前。"""
    QUEUE.extend([FinalStep(thought="够了", answer="好")])

    events = [(k, d) async for k, d in wired.chat_stream(1, 1, "/study-plan 排这周")]

    assert events[0][0] == "skill", f"第一个事件应该是 skill：{events[:3]}"
    assert events[0][1]["name"] == "study-plan"
    assert "排学习计划" in events[0][1]["description"]
    kinds = [k for k, _ in events]
    assert kinds.index("skill") < kinds.index("thought")


async def test_begin_chat_turn_records_skill_meta(wired, monkeypatch):
    """技能名要跟着用户消息落库（刷新后前端还能显示），未知名字也不拦（校验在流里）。"""
    saved: dict = {}

    async def fake_owner(db, user_id, conversation_id):
        return SimpleNamespace(id=conversation_id, title="旧标题")

    async def fake_create(db, conversation_id, role, content, **kwargs):
        saved.update({"role": role, "content": content, **kwargs})

    monkeypatch.setattr(wired, "ensure_owner", fake_owner)
    monkeypatch.setattr(wired.message_repo, "create", fake_create)
    monkeypatch.setattr(wired, "save_user_message", wired.save_user_message)

    db = FakeSession()
    await wired.begin_chat_turn(db, 1, 7, "/study-plan 排这周")
    assert saved["meta"] == {"skill": "study-plan"}

    saved.clear()
    await wired.begin_chat_turn(db, 1, 7, "普通聊天")
    assert saved["meta"] == {}


async def test_skill_name_lands_in_state(wired):
    """技能名必须进 state：resume 之后白名单还靠它成立（ctx 不跨轮）。"""
    from deepfocus.agent.skills import skill_of

    captured: dict = {}

    real_ctx = wired._agent_ctx

    async def spy_ctx(*args, **kwargs):
        ctx = await real_ctx(*args, **kwargs)
        captured["ctx"] = ctx
        return ctx

    wired_mod = wired
    original = wired_mod._agent_ctx
    wired_mod._agent_ctx = spy_ctx
    try:
        QUEUE.extend([FinalStep(thought="够了", answer="好")])
        async for _ in wired.chat_stream(1, 1, "排计划", "study-plan"):
            pass
    finally:
        wired_mod._agent_ctx = original

    assert captured["ctx"].skill is not None
    assert captured["ctx"].skill.name == "study-plan"
    # state 里也要有名字（拿 ctx 上的 spec 与"按 state 重查"对得上）
    assert skill_of({"skill": "study-plan"}, captured["ctx"]).name == "study-plan"