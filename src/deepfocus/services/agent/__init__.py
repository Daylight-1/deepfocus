"""Agent 相关的服务层。

为什么单独一个包（对齐 `services/rag/` 的组织方式）：
    这些东西只服务 Agent 链路：不对外提供 HTTP 语义，也不属于任何一个业务对象
    （空间 / 打卡 / 文档）。放一个包里，才能一眼看出「Agent 到底依赖哪些服务」。

成员：
    `toolbox/`      —— 工具盒子（分类服务）：
                       base.py 底座 / notes.py 检索 / study.py 统计 / plan.py 计划
                       `ToolBox` = 三者的合成，**一个注入点**
    `tool_trace.py` —— 留痕落库适配器（本包**唯一**开数据库连接的地方）

⭐ 计划能力的共享点在 **`repositories/plan_repo.py`（数据库 CRUD）**，不是 service：
    前端接口 → `services/plan_service.py` ─┐
                                            ├─→ `plan_repo` ─→ df_study_plan
    Agent 工具 → `services/agent/toolbox/plan.py` ┘
   两条链各自独立（各自规则、各自事务），只在数据访问层汇合。

⚠️ 别和包 `deepfocus.agent` 搞混，两者边界是硬的：
    `deepfocus.agent`           = 图（state / nodes / tools 定义），**不许碰 DB**
    `deepfocus.services.agent`  = 图要用到的服务，**碰 DB 就在这一层**
"""

from deepfocus.services.agent.tool_trace import make_tool_trace_writer, write_tool_trace
from deepfocus.services.agent.toolbox import (
    TelemetryWriter,
    ToolBox,
    ToolSpec,
    build_mcp_proxy_tools,
    load_tool_specs,
    wrap_toolbox,
)

__all__ = [
    "TelemetryWriter",
    "ToolBox",
    "ToolSpec",
    "build_mcp_proxy_tools",
    "load_tool_specs",
    "make_tool_trace_writer",
    "wrap_toolbox",
    "write_tool_trace",
]