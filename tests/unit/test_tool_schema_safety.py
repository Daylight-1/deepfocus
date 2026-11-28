"""工具 schema 的安全红线（A11）。

为什么单个一行测试值得单独一个文件：
  `user_id` / `space_id` / `thread_id` 一旦进了工具参数，模型就能"伪造身份"——
  这是 2026-11-24 删掉 `X-User-Id` 后门时定下的红线。现在它只靠评审时眼睛看，
  这里把它变成"改坏了测试会红"。
"""

from deepfocus.agent.tools import ALL_TOOLS

FORBIDDEN = ("user_id", "space_id", "thread_id", "conversation_id")


def test_no_identity_fields_in_tool_schema():
    """身份/归属类字段只能从 `runtime.context` 取，绝不能出现在工具参数里。"""
    offenders = []
    for t in ALL_TOOLS:
        # `.args` 是 LangChain 已给好的 JSON-schema 片段（`tool_call_schema` 是 pydantic 对象）
        props = set((t.args or {}).keys())
        for bad in FORBIDDEN:
            if bad in props:
                offenders.append(f"{t.name}.{bad}")
    assert not offenders, (
        "这些工具参数不该由模型提供（应从 AgentContext 取）：" + ", ".join(offenders)
    )


def test_every_tool_has_description():
    """没有描述的工具有模型也选不对（catalog 只渲染第一行）。"""
    missing = [t.name for t in ALL_TOOLS if not (t.description or "").strip()]
    assert not missing, f"这些工具缺 description：{missing}"


def test_tool_name_literal_matches_all_tools():
    """`react/schema.py` 的 ToolName 必须覆盖全部工具。

    2026-11-28 踩过：它曾是手写的 10 个名字，新加的工具模型**选不出来**
    （表现成"我没有写笔记的工具"）。
    """
    from typing import get_args

    from deepfocus.agent.react.schema import ToolName

    names = set(get_args(ToolName))
    assert names == {t.name for t in ALL_TOOLS}, (
        f"ToolName 与 ALL_TOOLS 不一致：多 {names - {t.name for t in ALL_TOOLS}}，"
        f"少 {{t.name for t in ALL_TOOLS}} - {names}"
    )