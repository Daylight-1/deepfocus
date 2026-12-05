"""MCP server 只暴露只读工具，不能把写工具带出去。"""

from deepfocus.mcp.server import mcp


def test_server_exposes_only_read_tools():
    tools = set(mcp._tool_manager._tools)
    assert tools == {"search_notes", "read_note", "list_plans", "get_study_stats", "get_note_metadata"}
    assert not ({"write_note", "delete_note", "save_plan", "delete_plan"} & tools)