from dataclasses import dataclass
from typing import Any


@dataclass
class AgentContext:
    """图级上下文：每请求构造一次，经 ainvoke(context=...) 传进图。"""

    user_id: int
    # ⚠️ 不能标成 ToolBox：会连带 import sqlalchemy（agent/ 不许碰 DB），
    # 也不能用 Protocol（pydantic 生成 schema 时会炸）。详见 docs/AGENT.md §4.2
    #
    # 为什么只有一个 toolbox、不再有 plan_tools：多一个字段就多一处"装配时忘传"，
    # 实测踩过（resume 没传 context → runtime.context 为 None → 整轮失败）。
    toolbox: Any
    # MCP tools/list 得到的动态工具目录；None = 用本地 ALL_TOOLS
    tools: list[Any] | None = None
    tool_mode: bool = True
    # 空间是记忆边界：检索/计划/统计都只在这个空间内（None = 还没空间化完的旧调用）
    space_id: int | None = None
    # 2026-11-28：科目是主组织维度。对话建的时候就带科目，出题/检索按它收窄；
    # None = 未分类（工具会回落到整个空间）
    subject_id: int | None = None
    # 三层记忆编译好的 prompt 片段（service 层调 services/memory 编好，agent/ 只负责拼进去）
    memory_block: str = ""
    # 本请求用的模型实例（BYOK：用户自己的 Key）；None = 用服务端默认
    llm: Any = None
    # 只读模式（评测/演示）：ToolBox 层直接拒绝写操作，不碰用户真实数据
    read_only: bool = False
    # 本轮技能的已解析对象（2026-12-08）：由 `agent/skills/apply.py::skill_of` 按 state 里的
    # 名字填进来，同轮后续步骤直接复用。标 Any 而不是 SkillSpec：
    # `ToolRuntime[AgentContext]` 生成工具 schema 时会解析嵌套类型，这里少一个可解析类型少一处炸点
    # （和 toolbox 同一个理由，见 AGENT.md §4.2）。
    skill: Any = None
