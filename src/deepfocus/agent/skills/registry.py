"""技能注册表：进程内缓存 + 按名字取用（2026-12-08）。

为什么要有缓存：`chat_model` 每一步决策都要确认"这一轮用的技能是什么"，
每步重读一次 md 文件是没必要的 IO。技能是静态资产（随代码走），
改了要重启或调用 `load_registry(refresh=True)` —— 和提示词一样，不做热重载。

⚠️ 只缓存**目录内容**，不缓存"当前会话用哪个技能"：那是 `ChatState.skill` 的事。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from deepfocus.agent.skills.loader import default_root, discover
from deepfocus.agent.skills.spec import SkillSpec
from deepfocus.core.exceptions import SkillInvalid, SkillNotFound


@dataclass(frozen=True)
class SkillRegistry:
    root: Path
    skills: Mapping[str, SkillSpec] = field(default_factory=dict)
    errors: Mapping[str, str] = field(default_factory=dict)

    def names(self) -> list[str]:
        return sorted(self.skills)

    def get(self, name: str | None) -> SkillSpec:
        """按名字取技能；取不到就报错（**不回落**到"没有技能"）。"""
        key = (name or "").strip()
        if not key:
            raise SkillNotFound("没有指定技能名")
        if key in self.skills:
            return self.skills[key]
        if key in self.errors:
            # 存在但坏了：把原因一起给出去，别让用户以为是拼错了
            raise SkillInvalid(f"技能「{key}」加载失败：{self.errors[key]}")
        available = "、".join(self.names()) or "（无）"
        raise SkillNotFound(f"没有这个技能：「{key}」。可用技能：{available}")

    def catalog(self) -> list[dict]:
        """给接口 / 提示词用的目录（不带正文，正文是加载时才展开的）。"""
        return [
            {"name": s.name, "description": s.description, "version": s.version}
            for s in self.skills.values()
        ]


_CACHE: dict[Path, SkillRegistry] = {}


def load_registry(root: Path | None = None, *, refresh: bool = False) -> SkillRegistry:
    """加载（或取缓存的）技能表。"""
    base = Path(root) if root is not None else default_root()
    base = base.resolve() if base.exists() else base
    if not refresh and base in _CACHE:
        return _CACHE[base]
    skills, errors = discover(base)
    registry = SkillRegistry(root=base, skills=skills, errors=errors)
    _CACHE[base] = registry
    return registry


def get_skill(name: str | None, *, root: Path | None = None) -> SkillSpec:
    return load_registry(root).get(name)


# 前缀式触发：用户直接打 `/study-plan 帮我排一下这周`。
# 为什么留这条：前端还没做技能选择器，靠它能先把"加载 → 执行"这条链跑通并演示；
# 以后有了选择器，这条就是给 CLI/评测用的同义入口。
_COMMAND_RE = re.compile(r"^\s*/([a-z0-9][a-z0-9-]{0,63})(?=\s|$)")


def skill_from_content(content: str) -> str | None:
    """从消息开头解析 `/技能名`，没有就返回 None。"""
    match = _COMMAND_RE.match(content or "")
    return match.group(1) if match else None