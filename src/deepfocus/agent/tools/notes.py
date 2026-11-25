"""检索类工具（给模型看的合同），实现在 `services/agent/toolbox/notes.py`。"""

from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from pydantic import Field

from deepfocus.agent.context import AgentContext


@tool
async def search_notes(
    query: Annotated[str, Field(min_length=1, max_length=200, description="检索式：用名词短语，别写整句提问")],
    top_k: Annotated[int, Field(ge=1, le=8, description="要几条证据片段，最多 8")] = 6,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """在用户自己的学习笔记里检索相关片段。

    什么时候用：用户问技术概念、要查某篇笔记写了什么、或者你需要引用他自己的笔记来回答。
    什么时候别用：闲聊、或与笔记无关的问题；笔记里没有就直接说没有，不要编。
    返回的是片段不是答案。片段像半句话、缺上下文时，用 fetch_chunk_context 展开后再答。
    """
    return await runtime.context.toolbox.search_notes(query, top_k)


@tool
async def fetch_chunk_context(
    chunk_id: Annotated[int, Field(description="要展开的片段 id，必须来自 search_notes 的返回")],
    window: Annotated[int, Field(ge=0, le=2, description="前后各展开几块，默认 1")] = 1,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """把某个检索片段前后相邻的笔记内容补回来（同一节 / 相邻块）。

    什么时候用：search_notes 的片段像半句话、缺上文，或者里面说「上面那个」「这种写法」而你不知道指什么。
    什么时候别用：片段已经能直接回答问题——展开会吃掉上下文预算；也不要对没搜过的 id 调用。
    """
    return await runtime.context.toolbox.fetch_chunk_context(chunk_id, window)