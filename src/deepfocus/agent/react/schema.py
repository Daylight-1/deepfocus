"""ReAct 一步的结构化契约（2026-11-27）。

两种形态，用 `kind` 区分：
    ActionStep —— 决定调一个工具
    FinalStep  —— 信息够了，直接回答

为什么套一层 StepEnvelope：`with_structured_output` 只接受 BaseModel，
直接传 `Annotated[Union[...]]` 会 TypeError（实测）。
"""

from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field

# 10 个工具名 —— 单一来源是 agent/tools/__init__.py::ALL_TOOLS，
# 这里手写一份是为了让 schema 独立可测（不 import 工具模块，避免把 DB 依赖带进来）。
# ⚠️ 加/删工具时**两处都要改**（或下一步改成从 ALL_TOOLS 生成）。
ToolName = Literal[
    "search_notes", "fetch_chunk_context",
    "get_study_stats", "list_spaces",
    "save_plan", "list_plans", "delete_plan",
    "remember_space", "remember_global", "recall_memory",
]


class ActionStep(BaseModel):
    """决定调用一个工具。"""

    kind: Literal["action"] = "action"
    thought: str = Field(max_length=200, description="为什么调这个工具，一句话；不要复述用户的问题")
    tool: ToolName
    args: dict = Field(default_factory=dict, description="工具参数，键名见工具说明")


class FinalStep(BaseModel):
    """信息够了，直接回答。"""

    kind: Literal["final"] = "final"
    thought: str = Field(max_length=200, description="为什么现在可以回答")
    answer: str


class StepEnvelope(BaseModel):
    """一步的结果：动作 或 收工。"""

    step: Annotated[Union[ActionStep, FinalStep], Field(discriminator="kind")]