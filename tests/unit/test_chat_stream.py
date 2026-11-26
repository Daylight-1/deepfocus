"""`chat_stream` 的装配线（不连库、不调模型）。

为什么需要这组测试：`chat_stream` 曾经同时留着新旧两段流式代码，`async for ... else` 是**合法语法**，
所以 `py_compile` 和既有测试都抓不到，实际一跑就 `RuntimeError: AgentContext.toolbox 未注入`。
这里用会流式的假模型（`GenericFakeChatModel`）把事件顺序钉住。
"""

from types import SimpleNamespace

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

import deepfocus.agent.nodes as nodes
from deepfocus.agent.graph import build_graph
from deepfocus.services import conversation_service as cs

BOUND: list[list[str]] = []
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


class StreamingStub(GenericFakeChatModel):
    """真会一块一块吐字；`bind_tools` 只记录，不产生工具调用。"""

    def bind_tools(self, tools, **kwargs):
        BOUND.append([t.name for t in tools])
        return self


def _stub():
    CALLS["n"] += 1
    return StreamingStub(messages=iter([AIMessage(content="你好 我是 学习助手")]))


@pytest.fixture
def wired(monkeypatch):
    graph = build_graph(InMemorySaver())
    monkeypatch.setattr(cs.runtime, "graph", graph)
    monkeypatch.setattr(cs, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(nodes, "get_chat_model", _stub)
    BOUND.clear()
    CALLS["n"] = 0
    return graph


async def test_tool_mode_streams_deltas(wired, monkeypatch):
    """工具模式：只有 delta，模型只被调一次（旧代码会让它跑两遍/直接炸）。"""
    monkeypatch.setattr(cs, "get_rag_settings", lambda: SimpleNamespace(prepass=False))

    events = [(kind, data) async for kind, data in cs.chat_stream(1, 1, "你好")]

    assert [k for k, _ in events] == ["delta"] * len(events), f"事件序列不对：{events}"
    assert "".join(d for _, d in events) == "你好 我是 学习助手"
    assert CALLS["n"] == 1, f"模型被调了 {CALLS['n']} 次，应该只有 1 次"


async def test_chat_mode_binds_all_tools(wired, monkeypatch):
    """聊天现在挂全量：写工具走确认卡 + resume（以前靠"不挂"防孤立 tool_calls）。"""
    monkeypatch.setattr(cs, "get_rag_settings", lambda: SimpleNamespace(prepass=False))

    async for _ in cs.chat_stream(1, 1, "你好"):
        pass

    bound = BOUND[0]
    assert "save_plan" in bound and "delete_plan" in bound, f"写工具没挂上：{bound}"
    assert len(bound) == 10, f"应该挂全量 10 个（7 工具 + 3 记忆）：{bound}"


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
    assert BOUND == [], "旧路径不该挂任何工具"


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