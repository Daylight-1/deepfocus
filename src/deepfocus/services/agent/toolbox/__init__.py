"""工具盒子：一个注入点，内部按类别组合。

    前端 /plans 接口 ─→ services/plan_service.py ─┐
                                                  ├─→ repositories/plan_repo.py ─→ df_study_plan
    Agent 工具 ──→ ToolBox.save_plan / list_plans / delete_plan ─┘

结构（分类文件，扁平方法）：
    `base.py`   底座：三态 helper、预算常量、留痕、TelemetryWriter
    `notes.py`  检索：search_notes / fetch_chunk_context
    `study.py`  统计：get_study_stats / list_spaces
    `plan.py`   计划：save_plan / list_plans / delete_plan
    `memory.py` 记忆：remember_space / remember_global / recall_memory

为什么用继承而不是"组合成三个属性"：
    `AgentContext` 只需要一个 `toolbox` 字段，工具里调用是扁平的
    `runtime.context.toolbox.save_plan(...)`。多一个属性就多一个"装配时忘传"的坑
    （实测踩过：`context.plan_tools` 忘记传 → 工具里 AttributeError，整轮失败）。

⚠️ 本包碰 DB；`deepfocus.agent`（图）**不许**碰 DB，两者边界是硬的。
"""

from __future__ import annotations

from deepfocus.services.agent.toolbox.base import (
    CHUNK_CONTENT_MAX_CHARS,
    FETCH_MAX_CHUNKS,
    STATS_BY_DATE_DAYS,
    BaseTools,
    TelemetryWriter,
    trace_tool_call,
)
from deepfocus.services.agent.toolbox.memory import MemoryTools
from deepfocus.services.agent.toolbox.mcp import (
    McpToolBox,
    ToolSpec,
    build_mcp_proxy_tools,
    load_tool_specs,
    wrap_toolbox,
)
from deepfocus.services.agent.toolbox.notes import NotesTools
from deepfocus.services.agent.toolbox.plan import PlanTools
from deepfocus.services.agent.toolbox.quiz import QuizTools
from deepfocus.services.agent.toolbox.study import StudyTools

__all__ = [
    "CHUNK_CONTENT_MAX_CHARS",
    "FETCH_MAX_CHUNKS",
    "STATS_BY_DATE_DAYS",
    "BaseTools",
    "MemoryTools",
    "McpToolBox",
    "NotesTools",
    "ToolSpec",
    "build_mcp_proxy_tools",
    "load_tool_specs",
    "QuizTools",
    "PlanTools",
    "StudyTools",
    "TelemetryWriter",
    "ToolBox",
    "trace_tool_call",
    "wrap_toolbox",
]


class ToolBox(NotesTools, StudyTools, PlanTools, MemoryTools, QuizTools):
    """每请求构造一次，经 `AgentContext` 注入到工具里。

    7 个方法按类别分别定义在三个文件里，这里只做"合成"——
    所以 `ToolBox()` 一次构造，工具里全部是扁平调用。
    """