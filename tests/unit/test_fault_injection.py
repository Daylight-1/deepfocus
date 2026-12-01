"""故障注入 wrapper 的单测：默认关闭；指定工具返回 degraded，且不执行原工具。"""

import json
from types import SimpleNamespace

from langchain_core.messages import ToolMessage

from deepfocus.agent.middleware import make_fault_wrapper


class FakeRequest:
    def __init__(self, name, call_id="call_1"):
        self.tool_call = {"name": name, "id": call_id, "args": {}}


async def test_fault_wrapper_disabled_by_default(monkeypatch):
    monkeypatch.delenv("EVAL_FAULT_TOOLS", raising=False)
    assert make_fault_wrapper() is None


async def test_fault_wrapper_blocks_selected_tool(monkeypatch):
    monkeypatch.setenv("EVAL_FAULT_TOOLS", "search_notes")
    wrapper = make_fault_wrapper()
    assert wrapper is not None

    called = []

    async def execute(request):
        called.append(request.tool_call["name"])
        return ToolMessage(content="real", tool_call_id=request.tool_call["id"])

    result = await wrapper(FakeRequest("search_notes"), execute)

    assert isinstance(result, ToolMessage)
    assert json.loads(result.content)["status"] == "degraded"
    assert called == [], "命中故障的工具不应该真的执行"


async def test_fault_wrapper_passes_other_tools(monkeypatch):
    monkeypatch.setenv("EVAL_FAULT_TOOLS", "search_notes")
    wrapper = make_fault_wrapper()

    async def execute(request):
        return SimpleNamespace(executed=request.tool_call["name"])

    result = await wrapper(FakeRequest("list_plans"), execute)
    assert result.executed == "list_plans"