"""Agent 的多轮工具 / 工具降级路径（A8）。

之前只有"单轮工具"的 e2e（查一次就回答），两条真实会走的路径**没有证据**：
  ① 模型查了还想查（`tool_round ≥ 2`）；
  ② 工具返回 `degraded`（embedding 超时 / 精排挂了）时，图还能不能收工。

两条都用假模型 + 内存 checkpointer，不花模型调用。
"""

from langchain_core.messages import AIMessageChunk, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

import deepfocus.agent.llm as llm_module
from deepfocus.agent.context import AgentContext
from deepfocus.agent.graph import build_graph
from deepfocus.agent.react.schema import ActionStep, FinalStep, StepEnvelope


class ScriptedModel:
    """按脚本吐决策：列表里是 ActionStep / FinalStep，吐完就收工。"""

    def __init__(self, steps: list):
        self.steps = list(steps)
        self.seen_messages = []

    def with_structured_output(self, schema, **kwargs):
        return self

    async def ainvoke(self, messages):
        self.seen_messages.append(messages)
        if self.steps:
            return StepEnvelope(step=self.steps.pop(0))
        return StepEnvelope(step=FinalStep(thought="够了", answer="最终答案"))

    async def astream(self, messages):
        yield AIMessageChunk(content="最终答案")


class FakeToolBox:
    """`degraded=True` 时检索返回降级载荷（真实链路里是 embedding/精排失败）。"""

    def __init__(self, degraded: bool = False):
        self.degraded = degraded
        self.calls: list[str] = []
        self._n = 0

    async def search_notes(self, query, top_k=6):
        self.calls.append(query)
        if self.degraded:
            return {
                "status": "degraded",
                "error": {"code": "RETRIEVAL_DEGRADED", "message": "embedding 超时"},
                "hint": "检索暂时不可用，请基于已有信息回答或告诉用户稍后再试。",
            }
        self._n += 1
        return {
            "status": "ok",
            "count": 1,
            "chunks": [
                {
                    "chunk_id": self._n,
                    "cite": self._n,
                    "source_name": f"note{self._n}.md",
                    "heading": "h",
                    "score": 0.9,
                    "content": "正文",
                }
            ],
        }

    async def get_study_stats(self, days=28):
        return {"status": "ok", "total_minutes": 0}

    async def list_spaces(self):
        return {"status": "ok", "spaces": []}


def _search(query: str) -> ActionStep:
    return ActionStep(thought="继续查", tool="search_notes", args={"query": query})


def _final(answer: str = "最终答案") -> FinalStep:
    return FinalStep(thought="信息够了", answer=answer)


async def _run(model, toolbox, thread: str):
    g = build_graph(InMemorySaver())
    return await g.ainvoke(
        {"messages": [HumanMessage("查一下")], "tool_rounds": 0, "cited_chunks": []},
        {"configurable": {"thread_id": thread}, "recursion_limit": 30},
        context=AgentContext(user_id=1, toolbox=toolbox, tool_mode=True),
    )


async def test_two_tool_rounds_then_final():
    """查两轮再收工：轮次累加、两轮引用都进列表、最后有正文。"""
    box = FakeToolBox()
    model = ScriptedModel([_search("第一轮"), _search("第二轮"), _final()])
    llm_module.get_chat_model = lambda: model

    out = await _run(model, box, "multi-1")

    assert box.calls == ["第一轮", "第二轮"], f"工具调用次数/顺序不对：{box.calls}"
    assert out["tool_rounds"] == 2, f"tool_rounds 应该累加到 2，实际 {out.get('tool_rounds')}"
    assert len(out["cited_chunks"]) == 2, f"两轮的块都该进引用：{out['cited_chunks']}"
    assert out["messages"][-1].content == "最终答案"


async def test_second_round_sees_first_round_result():
    """多轮的意义：第二轮模型必须能看到第一轮的工具结果（否则就是白查）。"""
    box = FakeToolBox()
    model = ScriptedModel([_search("第一轮"), _final()])
    llm_module.get_chat_model = lambda: model

    await _run(model, box, "multi-2")

    # 最后一次结构化调用看到的消息里，应包含第一轮的 ToolMessage
    last_msgs = model.seen_messages[-1]
    tool_msgs = [m for m in last_msgs if m.__class__.__name__ == "ToolMessage"]
    assert tool_msgs, f"模型没看到工具结果，消息类型：{[type(m).__name__ for m in last_msgs]}"
    assert "chunk_id" in str(tool_msgs[-1].content)


async def test_degraded_tool_still_answers():
    """工具降级（status=degraded）时图不能崩，模型应基于降级提示收工。"""
    box = FakeToolBox(degraded=True)
    model = ScriptedModel([_search("会失败的检索"), _final("检索暂时不可用，先这样")])
    llm_module.get_chat_model = lambda: model

    out = await _run(model, box, "degraded-1")

    # 正文由 write_answer 的 astream 产生（FinalStep.answer 只是提纲）
    assert out["messages"][-1].content == "最终答案"
    assert out["cited_chunks"] == [], "降级结果里没有块，引用列表应为空"
    assert out["tool_rounds"] == 1, "降级也是一轮工具，轮次要计"

    tool_msgs = [m for m in out["messages"] if m.__class__.__name__ == "ToolMessage"]
    assert tool_msgs and "degraded" in str(tool_msgs[-1].content), (
        f"降级状态没传给模型：{[str(m.content)[:60] for m in tool_msgs]}"
    )