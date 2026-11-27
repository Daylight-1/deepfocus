"""next_step 的契约（假模型：不调真模型、不连库）。

测的是"接线对不对"，不是"模型选得好不好" —— 后者只能靠真模型跑。
"""

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from deepfocus.agent.react.schema import ActionStep, FinalStep, StepEnvelope
from deepfocus.agent.react.step import next_step


class FakeStructured:
    """假装是 with_structured_output 返回的那个 Runnable。"""

    def __init__(self, step, seen):
        self._step = step
        self._seen = seen

    async def ainvoke(self, messages):
        self._seen.append(messages)  # 把实际发出去的消息记下来，供断言
        return StepEnvelope(step=self._step)


class FakeLLM:
    """只实现 next_step 用到的那一个方法（鸭子类型，不继承 BaseChatModel）。"""

    def __init__(self, step):
        self._step = step
        self.seen: list[list] = []
        self.schema = None

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return FakeStructured(self._step, self.seen)


async def test_returns_action_step():
    llm = FakeLLM(ActionStep(thought="需要查笔记", tool="search_notes", args={"query": "子图"}))
    r = await next_step(llm, "SYS", [HumanMessage("问")])

    assert isinstance(r, ActionStep)
    assert r.tool == "search_notes"
    assert r.args == {"query": "子图"}
    assert r.thought  # thought 不能是空串


async def test_returns_final_step():
    llm = FakeLLM(FinalStep(thought="材料足够", answer="这是答案"))
    r = await next_step(llm, "SYS", [HumanMessage("问")])

    assert isinstance(r, FinalStep)
    assert r.answer == "这是答案"


async def test_system_message_goes_first():
    """system 必须在最前、历史顺序不能变 —— 写错了模型会当没看见系统提示（不报错、只变笨）。"""
    llm = FakeLLM(FinalStep(thought="够", answer="a"))
    await next_step(llm, "我是系统提示", [HumanMessage("第一句"), AIMessage(content="第二句")])

    sent = llm.seen[0]
    assert isinstance(sent[0], SystemMessage)
    assert sent[0].content == "我是系统提示"
    assert [m.content for m in sent[1:]] == ["第一句", "第二句"]


async def test_uses_envelope_schema():
    """防止手滑把 schema 传成 ActionStep —— 那样 final 分支永远返回不了。"""
    llm = FakeLLM(FinalStep(thought="够", answer="a"))
    await next_step(llm, "S", [])

    assert llm.schema is StepEnvelope