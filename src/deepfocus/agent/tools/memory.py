"""记忆类工具（给模型看的合同），实现在 `services/agent/toolbox/memory.py`。

三个工具，作用域写在**工具名里**而不是参数里：
    remember_space   写当前空间（换空间就看不到）
    remember_global  写全局（跨空间：身份、长期目标、表达偏好）
    recall_memory    看看记住了什么
为什么不让模型自己填 scope：它会写错层级——把"这周先补 LangGraph"记成全局偏好，
或者把"我叫什么"记进某个空间。工具名即作用域，模型选工具但伪造不了层级。
"""

from typing import Annotated, Literal

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from pydantic import Field

from deepfocus.agent.context import AgentContext


@tool
async def remember_space(
    content: Annotated[str, Field(min_length=1, max_length=200, description="一句话结论，别抄原文")],
    kind: Annotated[
        Literal["fact", "decision", "episode"],
        Field(description="fact=事实 / decision=决定 / episode=某次经过"),
    ] = "fact",
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """把一条结论记到**当前学习空间**里（不会被别的空间看到）。

    什么时候用：用户说了"以后这个空间就按…来"、或者一轮讨论得出了明确结论
    （比如"先补 LangGraph 中断章，再做评测"）。
    什么时候别用：
      - 用户只是随口聊，没有形成结论；
      - 这条其实跨空间通用（偏好/身份/长期目标）→ 用 `remember_global`；
      - 内容是资料原文 → 那是资料库的事，不要往记忆里抄。
    ⚠️ 一条记忆只写**一句**话；重复说的同一条会自动合并，不用怕重复调用。
    """
    return await runtime.context.toolbox.remember_space(content, kind)


@tool
async def remember_global(
    content: Annotated[str, Field(min_length=1, max_length=200, description="一句话，跨空间有效的偏好/事实")],
    kind: Annotated[
        Literal["preference", "fact"], Field(description="preference=偏好 / fact=事实")
    ] = "preference",
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """把一条**跨空间有效**的偏好/事实记到全局（身份、目标、表达偏好）。

    什么时候用：用户说"以后都这样""我习惯…""我的目标是…"，或明确要求你记住。
    什么时候别用：跟某个学习空间绑定的结论 → 用 `remember_space`。
    """
    return await runtime.context.toolbox.remember_global(content, kind)


@tool
async def recall_memory(
    limit: Annotated[int, Field(ge=1, le=20, description="最多取几条，默认 10")] = 10,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """看看现在记住了什么（全局 + 当前空间）。

    什么时候用：用户问"你还记得…吗"，或者要给建议前想确认他之前定的方向。
    """
    return await runtime.context.toolbox.recall_memory(limit)