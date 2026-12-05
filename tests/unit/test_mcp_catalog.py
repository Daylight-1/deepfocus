"""MCP 工具目录渲染：模型看到的是 tools/list 的 name/description/args。"""

from deepfocus.agent.nodes.system import tool_catalog
from deepfocus.services.agent.toolbox.mcp import ToolSpec


def test_tool_catalog_can_render_mcp_specs():
    specs = [
        ToolSpec(
            name="search_notes",
            description="在当前空间检索笔记（MCP）。",
            args={"query": {"type": "string"}, "top_k": {"type": "integer", "default": 6}},
        )
    ]
    text = tool_catalog(specs)
    assert "search_notes(query: string, top_k: integer = 6)" in text
    assert "在当前空间检索笔记（MCP）" in text