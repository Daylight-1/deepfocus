"""MCP 上下文 token 单元测试：身份只来自 JWT，参数不可伪造。"""

from deepfocus.core.security import create_mcp_token, decode_mcp_token


def test_mcp_token_roundtrip():
    token = create_mcp_token(7, 9)
    payload = decode_mcp_token(token)
    assert payload is not None
    assert payload["sub"] == "7"
    assert payload["space_id"] == 9
    assert payload["aud"] == "deepfocus-mcp"
    assert "notes:read" in payload["scope"]


def test_mcp_token_tamper_is_rejected():
    token = create_mcp_token(7, 9)
    assert decode_mcp_token(token[:-2] + "xx") is None


def test_mcp_token_can_carry_no_space():
    payload = decode_mcp_token(create_mcp_token(7, None))
    assert payload is not None
    assert payload["space_id"] is None