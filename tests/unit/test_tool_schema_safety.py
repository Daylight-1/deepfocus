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


def test_action_step_accepts_dynamic_tool_names():
    """MCP-only 工具是运行时发现的，ActionStep 不能再把工具名锁死成静态 Literal。"""
    from deepfocus.agent.react.schema import ActionStep

    step = ActionStep(thought="查元数据", tool="get_note_metadata", args={"title": "X"})
    assert step.tool == "get_note_metadata"