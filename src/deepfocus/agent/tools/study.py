"""统计类工具（给模型看的合同），实现在 `services/agent/toolbox/study.py`。"""

from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from pydantic import Field

from deepfocus.agent.context import AgentContext


@tool
async def get_study_stats(
    days: Annotated[int, Field(ge=1, le=90, description="往前看多少天，默认 28")] = 28,
    *,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """读取用户最近 N 天的学习投入汇总：总时长、活跃天数、连续打卡天数、按科目分布。

    什么时候用：要排学习计划、判断哪门课投入不足、或用户问「我最近学得怎么样」。
    什么时候别用：用户问某一天的具体打卡细节——这里只有聚合数字，没有逐条记录。
    """
    return await runtime.context.toolbox.get_study_stats(days)


@tool
async def list_spaces(*, runtime: ToolRuntime[AgentContext]) -> dict:
    """列出用户创建的学习科目（空间），以及用户一共有多少篇笔记。

    什么时候用：需要知道用户把学习内容分成了哪几门；生成计划时 subject 只能从这里选。
    什么时候别用：用户问的是笔记内容本身——那要走 search_notes，别靠科目名猜。
    """
    return await runtime.context.toolbox.list_spaces()