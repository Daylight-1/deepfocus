"""历史压缩：按轮切 + 滚动摘要 + 失败降级（不连库、不调真模型）。

盯四类错误：
  ① 切在工具配对中间 → 孤儿 ToolMessage → 下一次模型调用 400；
  ② 只摘新切的一段、不接旧摘要 → 早期约束静默丢失；
  ③ 摘要调用失败把整轮打死（压缩是保护措施，不能自己变成故障源）；
  ④ 压缩后系统提示没带摘要 → 模型"忘掉前情"。
"""

from types import SimpleNamespace

import pytest
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    RemoveMessage,
    ToolMessage,
)
from langgraph.checkpoint.memory import InMemorySaver

import deepfocus.agent.history as history
import deepfocus.agent.llm as llm_module
from deepfocus.agent.context import AgentContext
from deepfocus.agent.graph import build_graph
from deepfocus.agent.nodes.system import react_system
from deepfocus.agent.nodes.write_answer import write_answer
from deepfocus.agent.react.schema import FinalStep, StepEnvelope


def _settings(max_tokens: int = 350, keep_turns: int = 1) -> SimpleNamespace:
    return SimpleNamespace(
        history_max_tokens=max_tokens,
        history_keep_turns=keep_turns,
        history_summary_max_chars=500,
    )


def _turn(i: int, *, with_tool: bool = False, chars: int = 20) -> list:
    """造一轮：Human →（可选 tool_calls + ToolMessage）→ AI。"""
    msgs = [HumanMessage(content=f"问题{i} " + "甲" * chars, id=f"h{i}")]
    if with_tool:
        msgs.append(
            AIMessage(
                content=f"先查{i}",
                id=f"a{i}",
                tool_calls=[
                    {"name": "search_notes", "args": {"query": f"q{i}"}, "id": f"tc{i}",
                     "type": "tool_call"}
                ],
            )
        )
        msgs.append(
            ToolMessage(
                content=f"结果{i} " + "乙" * chars,
                tool_call_id=f"tc{i}",
                name="search_notes",
                id=f"t{i}",
            )
        )
        msgs.append(AIMessage(content=f"答{i} " + "丙" * chars, id=f"f{i}"))
    else:
        msgs.append(AIMessage(content=f"答{i} " + "丙" * chars, id=f"a{i}"))
    return msgs


class SummaryModel:
    def __init__(self, text: str = "【摘要】用户在学 RAG，计划排到第 3 天", fail: bool = False):
        self.text = text
        self.fail = fail
        self.calls: list[list] = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        if self.fail:
            raise RuntimeError("摘要模型挂了")
        return AIMessage(content=self.text)


@pytest.fixture
def fake_count(monkeypatch):
    """把每条消息固定成 100 token，方便精确断言切点。"""
    monkeypatch.setattr(history, "message_tokens", lambda m: 100)
    monkeypatch.setattr(history, "get_agent_settings", lambda: _settings())
    return monkeypatch


async def test_under_budget_does_nothing(fake_count):
    msgs = _turn(1) + _turn(2)  # 4 条 = 400 token，预算 350？这里要超，改用大预算
    fake_count.setattr(history, "get_agent_settings", lambda: _settings(max_tokens=10_000))
    assert history.plan_trim(msgs, max_tokens=10_000, keep_turns=1) is None


async def test_trim_cuts_whole_turns_and_keeps_recent(fake_count):
    msgs = _turn(1) + _turn(2) + _turn(3) + _turn(4)  # 8 条 = 800 token
    plan = history.plan_trim(msgs, max_tokens=350, keep_turns=1)

    assert plan is not None
    assert plan.cut == 6, f"应该从第 4 轮开头切（下标 6），实际 {plan.cut}"
    assert len(plan.dropped) == 6 and [m.id for m in plan.kept] == ["h4", "a4"]
    assert isinstance(plan.kept[0], HumanMessage), "切完必须从用户消息开始"


async def test_trim_never_orphans_tool_calls(fake_count):
    msgs = _turn(1, with_tool=True) + _turn(2, with_tool=True)
    plan = history.plan_trim(msgs, max_tokens=50, keep_turns=1)
    assert plan is not None

    kept = plan.kept
    call_ids = {tc["id"] for m in kept if isinstance(m, AIMessage) for tc in (m.tool_calls or [])}
    result_ids = {m.tool_call_id for m in kept if isinstance(m, ToolMessage)}
    assert call_ids == result_ids, f"工具调用和结果没配对：{call_ids} vs {result_ids}"
    assert isinstance(kept[0], HumanMessage)


async def test_compact_rolls_previous_summary_into_new_one(fake_count):
    msgs = _turn(1) + _turn(2) + _turn(3)
    model = SummaryModel()
    ctx = SimpleNamespace(llm=model)

    update = await history.compact_if_needed(
        {"messages": msgs, "history_summary": "旧摘要：用户只考 408"}, ctx
    )

    assert update["history_summary"] == model.text
    assert len(update["messages"]) == 4
    assert all(isinstance(m, RemoveMessage) for m in update["messages"])
    # 旧摘要必须和新切掉的对话一起进提示词（否则早期约束会丢）
    prompt = model.calls[0][1].content
    assert "旧摘要：用户只考 408" in prompt
    assert "问题1" in prompt


async def test_compact_falls_back_when_summary_fails(fake_count):
    msgs = _turn(1) + _turn(2) + _turn(3)
    model = SummaryModel(fail=True)
    ctx = SimpleNamespace(llm=model)

    update = await history.compact_if_needed(
        {"messages": msgs, "history_summary": "旧摘要：用户只考 408"}, ctx
    )

    assert update["history_summary"].startswith("旧摘要：用户只考 408")
    assert "已省略" in update["history_summary"]
    assert len(update["messages"]) == 4, "摘要失败也必须截断，不能把超长历史放回去"


def test_message_tokens_counts_tool_call_json():
    plain = AIMessage(content="你好")
    with_tool = AIMessage(
        content="",
        tool_calls=[{"name": "search_notes", "args": {"query": "子图"}, "id": "1",
                     "type": "tool_call"}],
    )
    assert history.message_tokens(plain) >= 4
    assert history.message_tokens(with_tool) > history.message_tokens(plain), "工具参数必须计入 token"


def test_react_system_injects_summary():
    ctx = AgentContext(user_id=1, toolbox=object())
    text = react_system({"messages": [], "history_summary": "用户只考 408"}, ctx)
    assert "用户只考 408" in text
    assert "更早对话摘要" in text


async def test_write_answer_injects_summary():
    seen = {}

    class CaptureModel:
        async def astream(self, messages):
            seen["messages"] = messages
            yield AIMessageChunk(content="正文")

    runtime = SimpleNamespace(context=SimpleNamespace(llm=CaptureModel()))
    await write_answer(
        {
            "messages": [HumanMessage(content="问题")],
            "final_outline": "要点",
            "history_summary": "摘要Z：计划已确认",
        },
        runtime,
    )

    system = seen["messages"][0].content
    assert "摘要Z：计划已确认" in system, "写作提示没带摘要，收工那一步会忘掉前情"
    assert "要点" in system


# ---------------------------------------------------------------- 图级集成
class _Env:
    async def ainvoke(self, messages):
        return StepEnvelope(step=FinalStep(thought="直接答", answer="答案"))


class GraphModel:
    def with_structured_output(self, schema, **kwargs):
        return _Env()

    async def ainvoke(self, messages):
        return AIMessage(content="【摘要】图级压缩生效")

    async def astream(self, messages):
        yield AIMessageChunk(content="答案")


async def test_graph_compacts_before_model(monkeypatch):
    monkeypatch.setattr(history, "message_tokens", lambda m: 100)
    # keep=2：保留"当前轮 + 上一轮"（keep 的语义包含当前轮）
    monkeypatch.setattr(history, "get_agent_settings", lambda: _settings(keep_turns=2))
    monkeypatch.setattr(llm_module, "get_chat_model", lambda: GraphModel())

    graph = build_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "hist"}, "recursion_limit": 36}
    seeded = _turn(1) + _turn(2) + _turn(3) + _turn(4)
    await graph.aupdate_state(cfg, {"messages": seeded})

    out = await graph.ainvoke(
        {"messages": [HumanMessage(content="新问题", id="h9")]},
        cfg,
        context=AgentContext(user_id=1, toolbox=object(), tool_mode=True),
    )

    ids = [m.id for m in out["messages"]]
    assert out["history_summary"] == "【摘要】图级压缩生效"
    assert "h1" not in ids, f"最老的轮没被压掉：{ids}"
    assert "h4" in ids, "最近一轮必须保留"
    assert ids[0] == "h4", f"压缩后第一条应该是保留轮的用户消息，实际 {ids[:2]}"
