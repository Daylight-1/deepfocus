"""多智能体最小版（planner + reviewer）。

钉四件事：
  1. **flag 关 = 单 Agent 原样**（两个节点只做一次判断就放行，不调模型）；
  2. flag 开时 planner 的步骤真的进了 state 与系统提示；
  3. reviewer 打回会回 chat_model 重写，且**最多修 1 轮**（第二轮无论结果都交给 accept）；
  4. planner / reviewer 自己失败时**不阻塞这一轮**（规划是加分项，审查器不能变成故障源）。
"""

from types import SimpleNamespace

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

import deepfocus.agent.llm as llm_module
import deepfocus.agent.multi_agent as ma
from deepfocus.agent.context import AgentContext
from deepfocus.agent.graph import build_graph
from deepfocus.agent.multi_agent import PlanDraft, PlanStep, ReviewVerdict, render_plan, render_review_issues, tool_summary
from deepfocus.agent.nodes.system import react_system
from deepfocus.agent.react.schema import ActionStep, FinalStep, StepEnvelope
from deepfocus.agent.state import ChatState  # noqa: F401  （类型提示用）
from deepfocus.agent.task import TaskSpecDraft

QUEUE: list = []
REVIEWS: list = []
MODE = {"plan": "ok", "review": "ok"}

LONG_ANSWER = "这周的安排是这样：周一到周三各安排 90 分钟物理练习，周四留空复习错题，周五做一套综合卷。" * 2


class FakeToolBox:
    async def search_notes(self, query, top_k=6):
        return {"status": "ok", "count": 1, "chunks": [
            {"chunk_id": 1, "cite": 1, "source_name": "a.md", "heading": "h", "score": 0.9, "content": "正文"}
        ]}

    async def get_study_stats(self, days=28):
        return {"status": "ok", "total_minutes": 0}

    async def list_spaces(self):
        return {"status": "ok", "spaces": []}

    def reset_cites(self):
        pass


class _Stub:
    """按 schema 分流的结构化输出桩。"""

    def __init__(self, schema):
        self.schema = schema

    async def ainvoke(self, messages):
        if self.schema is TaskSpecDraft:
            return TaskSpecDraft(objective="排计划")
        if self.schema is PlanDraft:
            if MODE["plan"] == "fail":
                raise RuntimeError("planner 挂了")
            return PlanDraft(
                goal="给出一周计划",
                steps=[PlanStep(todo="先查最近打卡", tools=["get_study_stats"]),
                       PlanStep(todo="再排具体安排")],
                stop_when="给出可执行的安排",
            )
        if self.schema is ReviewVerdict:
            if MODE["review"] == "fail":
                raise RuntimeError("reviewer 挂了")
            return REVIEWS.pop(0)
        return StepEnvelope(step=QUEUE.pop(0))


class StubModel:
    def with_structured_output(self, schema, **kwargs):
        return _Stub(schema)

    async def astream(self, messages):
        yield AIMessageChunk(content=LONG_ANSWER)

    async def ainvoke(self, messages):
        # 2026-12-09：多智能体开着时 `write_answer` 走非流式（ainvoke），
        # 期待一条 AIMessage 正文，而不是下一步决策。
        return AIMessage(content=LONG_ANSWER)


def _ctx() -> AgentContext:
    return AgentContext(user_id=1, toolbox=FakeToolBox())


CFG = {"configurable": {"thread_id": "ma"}, "recursion_limit": 36}


def setup_function() -> None:
    QUEUE.clear()
    REVIEWS.clear()
    MODE.update({"plan": "ok", "review": "ok"})
    llm_module.get_chat_model = lambda: StubModel()


def _set_flag(monkeypatch, on: bool, rounds: int = 1):
    monkeypatch.setattr(
        ma, "get_agent_settings",
        lambda: SimpleNamespace(multi_agent_enabled=on, review_max_rounds=rounds),
    )


def _turn(text: str = "帮我排一下这周的学习计划") -> dict:
    return {"messages": [HumanMessage(content=text)]}


# ---------------------------------------------------------------- flag 关


async def test_flag_off_behaves_like_single_agent(monkeypatch):
    _set_flag(monkeypatch, False)
    graph = build_graph(InMemorySaver())

    QUEUE.extend([FinalStep(thought="够了", answer="一句话结论")])
    out = await graph.ainvoke(_turn("你好"), CFG, context=_ctx())

    assert out.get("plan_steps") == [], "flag 关时不该有任何规划产物"
    assert out.get("review_rounds") == 0
    assert out["messages"][-1].content.startswith(LONG_ANSWER[:20])


async def test_flag_off_planner_and_reviewer_do_not_call_model(monkeypatch):
    """flag 关时两个节点必须"零模型调用"放行，否则单 Agent 的延迟与成本都变了。"""
    _set_flag(monkeypatch, False)
    from deepfocus.agent.nodes.planner import planner
    from deepfocus.agent.nodes.reviewer import reviewer

    calls = []

    class Boom:
        def with_structured_output(self, *a, **kw):
            calls.append("called")
            raise AssertionError("flag 关时不该调模型")

        async def astream(self, *a, **kw):
            calls.append("called")

    ctx = AgentContext(user_id=1, toolbox=FakeToolBox(), llm=Boom())
    runtime = SimpleNamespace(context=ctx, stream_writer=None, state={})

    cmd1 = await planner({"messages": [HumanMessage(content="帮我排这周计划")]}, runtime)
    cmd2 = await reviewer({"messages": [HumanMessage(content="q")], "final_outline": "x"}, runtime)

    assert cmd1.goto == "chat_model" and cmd2.goto == "accept"
    assert calls == []


# ---------------------------------------------------------------- flag 开：planner


async def test_planner_steps_land_in_state_and_prompt(monkeypatch):
    _set_flag(monkeypatch, True)
    graph = build_graph(InMemorySaver())

    QUEUE.extend([FinalStep(thought="够了", answer="给结论")])
    out = await graph.ainvoke(_turn(), CFG, context=_ctx())

    assert [s["todo"] for s in out["plan_steps"]] == ["先查最近打卡", "再排具体安排"]
    assert out["plan_goal"] == "给出一周计划"

    prompt = react_system({"plan_goal": out["plan_goal"], "plan_steps": out["plan_steps"]},
                          SimpleNamespace(tools=None, skill=None, memory_block=""))
    assert "执行计划（planner）" in prompt
    assert "先查最近打卡" in prompt


async def test_planner_failure_does_not_block(monkeypatch):
    """planner 挂了就跳过规划：一轮照常收工。"""
    _set_flag(monkeypatch, True)
    MODE["plan"] = "fail"
    graph = build_graph(InMemorySaver())

    QUEUE.extend([FinalStep(thought="够了", answer="给结论")])
    out = await graph.ainvoke(_turn(), CFG, context=_ctx())

    assert out.get("plan_steps") == []
    assert out["messages"][-1].content.startswith(LONG_ANSWER[:20])


async def test_planner_skips_simple_chat(monkeypatch):
    """一句"你好"不该先排三步（`is_complex_task` 的判据）。"""
    _set_flag(monkeypatch, True)
    graph = build_graph(InMemorySaver())

    QUEUE.extend([FinalStep(thought="够了", answer="你好")])
    out = await graph.ainvoke(_turn("你好"), CFG, context=_ctx())

    assert out.get("plan_steps") == []


# ---------------------------------------------------------------- flag 开：reviewer


async def test_reviewer_pass_goes_to_accept(monkeypatch):
    _set_flag(monkeypatch, True)
    REVIEWS.append(ReviewVerdict(verdict="pass"))
    graph = build_graph(InMemorySaver())

    QUEUE.extend([FinalStep(thought="够了", answer="给结论")])
    out = await graph.ainvoke(_turn(), CFG, context=_ctx())

    assert out.get("review_rounds") == 0
    assert out.get("review_issues") == []


async def test_reviewer_revise_rewrites_without_leaking_draft(monkeypatch):
    """打回 → 回 chat_model 重写 → 第二次仍打回 → 达上限，交给 accept（不再循环）。

    ⭐ 2026-12-09 起还要保证：**用户只看到最终版**。草稿不进 messages、不推 delta，
    所以 messages 里只会有一条 assistant 回答（之前会拼成"废稿 + 重写"两段）。
    """
    _set_flag(monkeypatch, True, rounds=1)
    REVIEWS.extend([ReviewVerdict(verdict="revise", issues=["没给依据"], fix_hint="补来源"),
                    ReviewVerdict(verdict="revise", issues=["还是没依据"])])
    graph = build_graph(InMemorySaver())

    # 两轮决策：第一次收工 → 被打回 → 第二次再收工
    QUEUE.extend([FinalStep(thought="够了", answer="第一版要点"),
                  FinalStep(thought="按打回意见改", answer="第二版要点")])
    out = await graph.ainvoke(_turn(), CFG, context=_ctx())

    assert out.get("review_rounds") == 1, "只允许修 1 轮"
    assert "没依据" in " ".join(out.get("review_issues") or [])
    answers = [m for m in out["messages"] if type(m).__name__ == "AIMessage" and m.content]
    assert len(answers) == 1, f"用户不该看到两版回答：{[a.content[:20] for a in answers]}"
    assert out.get("answer_draft") == "", "发布后草稿要清空"


async def test_reviewer_failure_treated_as_pass(monkeypatch):
    _set_flag(monkeypatch, True)
    MODE["review"] = "fail"
    graph = build_graph(InMemorySaver())

    QUEUE.extend([FinalStep(thought="够了", answer="给结论")])
    out = await graph.ainvoke(_turn(), CFG, context=_ctx())

    assert out.get("review_rounds") == 0, "审查器挂了不能把这一轮变成失败"


async def test_reviewer_skips_short_answer(monkeypatch):
    """一两句话的回答不审（多半是"我查不到"这类急事）。"""
    _set_flag(monkeypatch, True)
    from deepfocus.agent.nodes.reviewer import reviewer

    ctx = AgentContext(user_id=1, toolbox=FakeToolBox())

    class Boom:
        def with_structured_output(self, *a, **kw):
            raise AssertionError("短回答不该调 reviewer")

    ctx.llm = Boom()
    runtime = SimpleNamespace(context=ctx, stream_writer=None)
    state = {"messages": [HumanMessage(content="q"), type("M", (), {"content": "没有查到"})()]}
    cmd = await reviewer(state, runtime)
    assert cmd.goto == "accept"


# ---------------------------------------------------------------- 纯函数


def test_render_plan_and_issues():
    text = render_plan("目标A", [{"todo": "第一步", "tools": ["search_notes"]}, {"todo": "第二步", "tools": []}])
    assert "目标A" in text and "1. 第一步（可用：search_notes）" in text and "2. 第二步" in text

    issues = render_review_issues(["没给依据"], "补来源")
    assert "被 reviewer 打回" in issues and "没给依据" in issues and "补来源" in issues
    assert render_review_issues([]) == ""


def test_tool_summary_counts():
    def msg(name):
        return SimpleNamespace(tool_calls=[{"name": name}])

    assert tool_summary([msg("search_notes"), msg("search_notes"), msg("get_study_stats")]) == "search_notes×2、get_study_stats"
    assert tool_summary([SimpleNamespace(tool_calls=[])]) == ""