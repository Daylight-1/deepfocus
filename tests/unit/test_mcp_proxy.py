"""MCP spec → LangChain proxy tool：MCP-only 工具也要能进 ToolNode。"""

from deepfocus.services.agent.toolbox.mcp import ToolSpec, build_mcp_proxy_tools


def test_build_proxy_tools_from_mcp_specs():
    spec = ToolSpec(
        name="get_note_metadata",
        description="返回笔记元数据",
        args={"title": {"type": "string", "description": "标题"}},
        required=("title",),
    )
    tools = build_mcp_proxy_tools([spec])
    assert len(tools) == 1
    assert tools[0].name == "get_note_metadata"
    assert tools[0].description == "返回笔记元数据"
    assert "title" in tools[0].args