"""技能（Skill）的规格对象（2026-12-08）。

一个技能 = **一个目录 + 一份 `SKILL.md`**，格式对齐 agentskills.io 的开放规范：

```markdown
---
name: study-plan
description: 排一周学习计划。用户说「帮我排这周计划」时用。
allowed-tools: list_spaces get_study_stats save_plan
metadata:
  version: "0.1.0"
---

正文 = 给模型的指令（可以是步骤、判断标准、禁止事项）。
```

为什么这件事放在 `agent/`：读一个 md、解析字符串，不碰 DB、不调模型，
所以能纯单测；同时它属于「模型看到什么」，与 `agent/prompts/` 同级。

⭐ 技能与「提示词」的区别：提示词是**always on** 的全局规矩，技能是**按需加载**的一段
指令 + 一份工具白名单。加载与否由 `ChatState.skill` 决定（见 `apply.py`）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class SkillSpec:
    """一份技能的只读快照（加载后不再变，避免运行中被悄悄改掉）。"""

    name: str
    description: str
    instructions: str
    # None = 不做限制（用全量工具）；空 tuple 视为"配置错误"，加载时就会被拒
    allowed_tools: tuple[str, ...] | None = None
    version: str | None = None
    path: Path | None = None
    metadata: dict = field(default_factory=dict)

    def render(self) -> str:
        """拼成注入系统提示的一段文本。

        ⚠️ 白名单必须**同时**写进提示词：只在代码里拦工具，模型不知道边界，
        会一直试被拒的工具（实测走 fallback，一轮直接作废）。
        """
        parts = [f"【当前技能：{self.name}】", self.description.strip()]
        if self.instructions.strip():
            parts.append(self.instructions.strip())
        if self.allowed_tools:
            parts.append(
                "本技能只允许使用这些工具："
                + "、".join(self.allowed_tools)
                + "。需要其它能力时，先向用户说明，不要硬凑。"
            )
        return "\n\n".join(p for p in parts if p)