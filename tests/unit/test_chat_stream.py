"""`chat_stream` 的装配线（不连库、不调模型）。

为什么需要这组测试：`chat_stream` 曾经同时留着新旧两段流式代码，`async for ... else` 是**合法语法**，
所以 `py_compile` 和既有测试都抓不到，实际一跑就 `RuntimeError: AgentContext.toolbox 未注入`。
这里用会流式的假模型（`GenericFakeChatModel`）把事件顺序钉住。
"""

from types import SimpleNamespace

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from deepfocus.agent.react.schema import FinalStep, StepEnvelope
from langgraph.checkpoint.memory import InMemorySaver

import deepfocus.agent.llm as llm_module
from deepfocus.agent.graph import build_graph
from deepfocus.services import conversation_service as cs

SCHEMAS: list[object] = []
CALLS = {"n": 0}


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
        """chat_stream 会查会话的 space_id（`_conversation_space_id`），这里返回空结果即可。"""

        class _Result:
            def scalar_one_or_none(self):
                return None

            def scalar(self):
                return None

            def all(self):
                return []

        return _Result()


class _Env:
    """假装是 with_structured_output 返回的 Runnable：直接给一个 FinalStep。"""

    async def ainvoke(self, messages):
        return StepEnvelope(step=FinalStep(thought="直接回答", answer="你好 我是 学习助手"))


class StreamingStub(GenericFakeChatModel):
    """旧 RAG 路径（tool_mode=False）用它，真会一块一块吐字；新路径走结构化。"""

    def with_structured_output(self, schema, **kwargs):
        SCHEMAS.append(schema)
        return _Env()


def _stub():
    CALLS["n"] += 1
    return StreamingStub(messages=iter([AIMessage(content="你好 我是 学习助手")]))


@pytest.fixture
def wired(monkeypatch):
    graph = build_graph(InMemorySaver())
    monkeypatch.setattr(cs.runtime, "graph", graph)
    monkeypatch.setattr(cs, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(llm_module, "get_chat_model", _stub)
    SCHEMAS.clear()
    CALLS["n"] = 0
    return graph


async def test_tool_mode_streams_deltas(wired, monkeypatch):
    """工具模式：收工时用一次真流式调用写正文，token 逐块到达（方案②）。

    2026-11-27 两次变更：
      - 决策层换结构化输出 → 正文一度只能整段传（当时断言 [delta] 只有一条）；
      - 收工加 `_stream_final()` → 正文重新逐 token 流，断言回到"多条 delta"。
    """
    monkeypatch.setattr(cs, "get_rag_settings", lambda: SimpleNamespace(prepass=False))

    events = [(kind, data) async for kind, data in cs.chat_stream(1, 1, "你好")]

    kinds = [k for k, _ in events]
    assert kinds[0] == "thought", f"第一步应该是 thought（过程先到），实际 {kinds[:3]}"
    assert [k for k in kinds if k == "delta"] == ["delta"] * kinds.count("delta"), f"事件序列不对：{kinds}"
    assert "".join(d for k, d in events if k == "delta") == "你好 我是 学习助手"
    assert len([k for k in kinds if k == "delta"]) > 1, "应该是多条 delta（真流式），不是一条整段"


async def test_tool_mode_uses_envelope_schema(wired, monkeypatch):
    """新决策层必须用 StepEnvelope（传错 schema → final 分支永远走不到）。"""
    monkeypatch.setattr(cs, "get_rag_settings", lambda: SimpleNamespace(prepass=False))

    async for _ in cs.chat_stream(1, 1, "你好"):
        pass

    assert SCHEMAS and SCHEMAS[0] is StepEnvelope, f"schema 不对：{SCHEMAS}"


async def test_prepass_still_emits_sources(wired, monkeypatch):
    """旧路径（RAG_PREPASS=1）必须仍然"先推 sources 再出正文"，否则引用展示就丢了。"""
    monkeypatch.setattr(cs, "get_rag_settings", lambda: SimpleNamespace(prepass=True))
    monkeypatch.setattr(cs, "SECTION_EXPAND_ENABLED", False)

    async def fake_search(db, user_id, content, **kw):
        return [{"chunk_id": 1, "source_name": "a.md", "heading": "h", "score": 0.9, "content": "正文"}]

    async def fake_trace_create(db, **kw):
        return None

    monkeypatch.setattr(cs, "search_reranked", fake_search)
    monkeypatch.setattr(cs, "trace_repo", SimpleNamespace(create=fake_trace_create))

    events = [(kind, data) async for kind, data in cs.chat_stream(1, 1, "子图怎么合并")]

    kinds = [k for k, _ in events]
    assert kinds[0] == "sources", f"第一个事件应该是 sources，实际 {kinds}"
    assert events[0][1][0]["chunk_id"] == 1
    assert kinds.count("delta") > 0
    assert SCHEMAS == [], "旧路径不该走结构化输出"


async def test_missing_context_still_raises(wired, monkeypatch):
    """回归项：入口漏传 context 必须炸在 dispatch，而不是静默给出 None。"""
    monkeypatch.setattr(cs, "get_rag_settings", lambda: SimpleNamespace(prepass=False))

    import deepfocus.agent.graph as graph_mod

    class NoContextGraph:
        async def astream(self, *a, **kw):
            kw.pop("context", None)          # 模拟调用方漏传
            async for item in build_graph(InMemorySaver()).astream(*a, **kw):
                yield item

        async def aget_state(self, *a, **kw):
            # `_settle_pending` 会先读一次状态；这里当作"没有悬挂中断"
            return SimpleNamespace(next=(), values={})

    monkeypatch.setattr(cs.runtime, "graph", NoContextGraph())
    with pytest.raises(RuntimeError, match="context"):
        async for _ in cs.chat_stream(1, 1, "你好"):
            pass