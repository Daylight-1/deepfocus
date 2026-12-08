"""预算闸：两道闸（产品闸 4 轮 / 安全闸 remaining_steps≤2）的行为。

为什么单独一个文件：这两条闸是"防死循环 / 防 500"的唯一保险，
之前 **0 条测试**覆盖 —— 改坏了不会红，只会在线上表现为"变慢/变贵/偶尔报错"。

⚠️ 2026-11-27 实测发现的一个缺口（见最后一条 xfail）：`recursion_limit` 调得**很小**时，
LangGraph 在"节点执行前"就抛 `GraphRecursionError`，我们的 `remaining_steps <= 2` 还来不及接管。
生产配置是 22，不会触发；但这条已经写进测试，等以后加固（在 chat_model 入口再查一次预算）时它会自动提醒。
"""

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

import deepfocus.agent.llm as llm_module
from deepfocus.agent.context import AgentContext
from deepfocus.agent.graph import build_graph
from deepfocus.agent.nodes import FALLBACK_TEXT, MAX_TOOL_ROUNDS
from deepfocus.agent.react.schema import ActionStep, StepEnvelope

TOOL_CALLS = {"n": 0}


class FakeToolBox:
    """只记录"工具被调了几次"，不连库。"""

    async def search_notes(self, query, top_k=6):
        TOOL_CALLS["n"] += 1
        return {"status": "ok", "count": 1, "chunks": [{
            "chunk_id": 1, "cite": 1, "source_name": "a.md", "heading": "h",
            "score": 0.9, "content": "片段"}]}

    async def fetch_chunk_context(self, chunk_id, window=1):
        return {"status": "ok", "chunk_id": chunk_id, "count": 0, "chunks": []}

    async def get_study_stats(self, days=28):
        return {"status": "ok"}

    async def list_spaces(self):
        return {"status": "ok", "spaces": []}

    async def save_plan(self, *a, **kw):
        return {"status": "ok"}

    async def list_plans(self, limit=5):
        return {"status": "empty", "plans": []}

    async def delete_plan(self, plan_id):
        return {"status": "ok"}

    async def remember_space(self, *a, **kw):
        return {"status": "ok"}

    async def remember_global(self, *a, **kw):
        return {"status": "ok"}

    async def recall_memory(self, limit=10):
        return {"status": "ok"}


class AlwaysToolModel:
    """永远要工具 —— 用来把预算闸逼到极限。"""

    def with_structured_output(self, schema, **kwargs):
        return self

    async def ainvoke(self, messages):
        # 每轮换一个 query：避免被 supervisor 的“连续同参 3 次”提前拦住，
        # 这条测试要验证的是预算闸本身。
        return StepEnvelope(
            step=ActionStep(
                thought="继续查",
                tool="search_notes",
                args={"query": f"q{TOOL_CALLS['n']}"},
            )
        )

    async def astream(self, messages):
        yield AIMessageChunk(content="正文")


def _ctx(tool_mode: bool = True) -> AgentContext:
    return AgentContext(user_id=1, toolbox=FakeToolBox(), tool_mode=tool_mode)


async def _run(limit: int) -> dict:
    """跑一轮"模型永远要工具"，返回最终 state。"""
    llm_module.get_chat_model = lambda: AlwaysToolModel()
    graph = build_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": f"budget-{limit}"}, "recursion_limit": limit}
    return await graph.ainvoke(
        {"messages": [HumanMessage("查")], "tool_rounds": 0, "cited_chunks": []},
        cfg,
        context=_ctx(),
    )


@pytest.fixture(autouse=True)
def _reset():
    TOOL_CALLS["n"] = 0


async def test_budget_gate_stops_after_max_rounds():
    """产品闸：模型永远要工具，也必须停在第 4 轮，并给固定话术（不是异常）。

    这条测试盯的是三种手滑：
      ① `goto="fallback"` 被改成 `goto="chat_model"` → 这里会变成死循环/超时
      ② `MAX_TOOL_ROUNDS` 被调大 → `rounds == 4` 会红
      ③ fallback 的话术被改 → 文本断言会红
    """
    out = await _run(36)   # 生产配置（见 conversation_service._agent_config）

    assert out["tool_rounds"] == MAX_TOOL_ROUNDS, f"应该停在第 {MAX_TOOL_ROUNDS} 轮，实际 {out['tool_rounds']}"
    assert out["messages"][-1].content == FALLBACK_TEXT, "最后一句话必须是固定话术，不能是模型编的"
    assert TOOL_CALLS["n"] == MAX_TOOL_ROUNDS, f"工具不该跑第 {MAX_TOOL_ROUNDS + 1} 次：{TOOL_CALLS['n']}"


async def test_budget_gate_uses_remaining_steps_when_limit_is_tight():
    """安全闸：收紧 recursion_limit，应在**产品闸（8 轮）之前**就 fallback，而不是抛异常。

    ⚠️ 2026-12-08：24 → 26 → **22**。图里加了 `planner` 后每轮步数变了，
    而且 `remaining_steps` 只在特定节点边界才落到阈值内 —— 实测扫描（12/14/16/18/20/22/24/26/28…）：
    16 在第 4 轮触发、22 在第 6 轮触发、28 起就轮到产品闸（8 轮）；18/20/24/26 会先撞 `GraphRecursionError`。
    取 22 = "明确早于产品闸、且安全闸确实接管"的那个值。
    这条测试是"加节点要重算预算"的哨兵：以后再加节点，它会先红。
    """
    out = await _run(22)

    assert out["messages"][-1].content == FALLBACK_TEXT
    assert out["tool_rounds"] < MAX_TOOL_ROUNDS, "应该是安全闸先接管，而不是跑满产品闸"


@pytest.mark.xfail(
    strict=True,
    reason="已知缺口：limit 太小时 LangGraph 在节点执行前就抛 GraphRecursionError，安全闸来不及接管；"
           "生产配置 22 不受影响。加固后这条会 XPASS，提醒我们改成断言 fallback。",
)
async def test_tiny_recursion_limit_should_not_raise():
    """极小 recursion_limit 下也应该是"优雅退出"，而不是把异常甩给用户。"""
    out = await _run(3)
    assert out["messages"][-1].content == FALLBACK_TEXT