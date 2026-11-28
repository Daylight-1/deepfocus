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

from deepfocus.agent.tools import ALL_TOOLS

# 工具名**从 ALL_TOOLS 生成**（2026-11-28 修）：
# 之前这里是手写的 10 个名字，加 `write_note` 等 4 个工具后忘了同步 ——
# 模型被 schema 的 Literal 卡住，只能从旧 10 个里选，表现成"我没有写笔记的工具"（PITFALLS #62）。
ToolName = Literal[tuple(t.name for t in ALL_TOOLS)]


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