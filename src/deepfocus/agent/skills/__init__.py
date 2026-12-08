"""技能层（2026-12-08）。

    spec.py      技能规格对象（SkillSpec + 注入提示词的渲染）
    loader.py    SKILL.md 的发现与解析（纯函数，可单测）
    registry.py  进程内缓存 + 按名字取用 + `/技能名` 触发解析
    apply.py     把本轮技能落到工具白名单与提示词上

⭐ 设计要点：技能不是"另一张图"，也不新增节点 —— 它是**每轮的一段指令 + 一份工具白名单**，
存在 `ChatState.skill`（字符串）里。这样 `resume` 之后白名单还在，图形状一点没变。
"""

from deepfocus.agent.skills.apply import effective_tools, skill_of, tools_for_skill
from deepfocus.agent.skills.loader import (
    SKILL_FILE,
    default_root,
    discover,
    load_skill_dir,
    parse_skill,
    split_frontmatter,
)
from deepfocus.agent.skills.registry import (
    SkillRegistry,
    get_skill,
    load_registry,
    skill_from_content,
)
from deepfocus.agent.skills.spec import SkillSpec

__all__ = [
    "SKILL_FILE",
    "SkillRegistry",
    "SkillSpec",
    "default_root",
    "discover",
    "effective_tools",
    "get_skill",
    "load_registry",
    "load_skill_dir",
    "parse_skill",
    "skill_from_content",
    "skill_of",
    "split_frontmatter",
    "tools_for_skill",
]