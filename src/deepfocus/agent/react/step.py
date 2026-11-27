"""一步决策：把「模型这一步想干什么」变成明确的对象（2026-11-27）。

只调一次模型，不执行工具、不碰图、不写库 —— 所以能纯单测（假模型即可）。
"""

from __future__ import annotations

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, SystemMessage

from deepfocus.agent.react.schema import ActionStep, FinalStep, StepEnvelope


async def next_step(
    llm: BaseChatModel,
    system: str,
    messages: list[BaseMessage],
) -> ActionStep | FinalStep:
    """让模型走一步：要么给一个动作，要么给最终回答。

    ⚠️ 不要在这里 bind_tools：结构化输出与工具绑定互斥。
    ⚠️ system 由调用方拼（要含工具清单）——模型现在看不到 tool schema 了。
    """
    structured = llm.with_structured_output(StepEnvelope, method="function_calling")
    envelope = await structured.ainvoke([SystemMessage(content=system), *messages])
    return envelope.step