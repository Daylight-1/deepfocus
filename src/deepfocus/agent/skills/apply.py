"""把「本轮用哪个技能」落到工具集与提示词上（2026-12-08）。

三条硬约束：
    1. **技能名存在 `ChatState.skill` 里**，不是存在 `AgentContext` 里 ——
       因为 `resume`（确认卡之后）**不经过 `dispatch`**，只有 state 会随 checkpoint 留下来；
       存在 ctx 里的话，用户点完确认就回到了"全量工具"，白名单形同虚设。
    2. 未知技能 → 抛异常（`SkillNotFound` / `SkillInvalid`），**不静默回落**。
    3. 白名单只提供**收窄**能力：`allowed_tools` 里点名了不存在的工具时直接忽略，
       不会凭空造出工具（MCP 动态工具与本地工具都按 `name` 匹配）。
"""

from __future__ import annotations

from typing import Any

from deepfocus.agent.skills.registry import get_skill
from deepfocus.agent.skills.spec import SkillSpec
from deepfocus.agent.tools import ALL_TOOLS


def skill_of(state: Any, ctx: Any) -> SkillSpec | None:
    """本轮技能（没有就 None）。按 state 里的名字取，取到后记到 ctx 上复用。

    每步决策都会调一次：先看 ctx 上是否已经解析过同名技能，避免重复查找。
    """
    if isinstance(state, dict):
        name = (state.get("skill") or "").strip()
    else:  # 测试/旧调用可能塞 SimpleNamespace
        name = (getattr(state, "skill", "") or "").strip()
    if not name:
        return None
    cached = getattr(ctx, "skill", None)
    if isinstance(cached, SkillSpec) and cached.name == name:
        return cached
    spec = get_skill(name)
    try:
        ctx.skill = spec  # dataclass，允许赋值；同轮后续步骤直接命中缓存
    except Exception:  # noqa: BLE001 —— 只读实现（SimpleNamespace 之类）就当没缓存
        pass
    return spec


def tools_for_skill(tools: list | None, spec: SkillSpec | None) -> list:
    """按技能白名单收窄工具；`spec` 为空或没配白名单时原样返回。"""
    base = list(tools or ALL_TOOLS)
    if spec is None or not spec.allowed_tools:
        return base
    allowed = set(spec.allowed_tools)
    return [t for t in base if getattr(t, "name", None) in allowed]


def effective_tools(ctx: Any, state: Any = None) -> list:
    """本轮**生效**的工具集：`ctx.tools`（MCP 或本地全量）按技能白名单收窄。"""
    spec = getattr(ctx, "skill", None)
    if state is not None:
        spec = skill_of(state, ctx) or spec
    return tools_for_skill(getattr(ctx, "tools", None), spec if isinstance(spec, SkillSpec) else None)