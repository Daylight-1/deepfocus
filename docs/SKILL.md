# DeepFocus · 技能（Skill）

> 版本 **v0.1.0**（2026-12-08）。本文只写"技能怎么定义、怎么加载、怎么生效"；
> 工具契约见 [`AGENT.md`](AGENT.md)，图形状见 `ARCH.md` §11.4。

## 1. 一句话

**技能 = 一段按需加载的指令 + 一份工具白名单**。
和提示词的区别：提示词永远在，技能要"点名"才进上下文，并且会把模型能用的工具收窄。

为什么需要它：`study-plan` 这类流程（先查科目 → 再查打卡 → 最后交一份可确认的计划）
写进全局系统提示会污染所有对话；写成技能，只在用户说"帮我排计划"时生效。

## 2. 目录与文件

```text
skills/                       ← 仓库根；部署时可用 AGENT_SKILLS_DIR 覆盖
└── study-plan/
    └── SKILL.md              ← 必须有；文件名大小写敏感
```

`SKILL.md` = YAML frontmatter + Markdown 正文（正文就是给模型的指令）：

```markdown
---
name: study-plan                       # 必填，必须等于目录名，^[a-z0-9]+(-[a-z0-9]+)*$，≤64
description: 排学习计划（按天，1~31 天）。用户说"帮我排这周计划"时用。   # 必填，≤1024
allowed-tools: list_spaces get_study_stats save_plan                  # 可选，空格分隔（或 YAML 列表）
metadata:                              # 可选，string→string
  version: "0.1.0"
---

正文：步骤、判断标准、禁止事项。**空正文会被拒**。
```

字段与校验（`agent/skills/loader.py`）：

| 规则 | 为什么 |
|---|---|
| `name` 必须等于目录名 | 否则"按名字加载"没有唯一答案 |
| `description` 必填且 ≤1024 | 模型靠它判断"什么时候用这个技能" |
| 正文不能为空 | 只有 frontmatter 的技能没有任何价值 |
| `allowed-tools` 配了但为空 → 报错 | "以为限制了、其实没限制"是最危险的失败方式 |
| 白名单里写了不存在的工具 → 忽略（precheck 会红） | 不凭空造工具；但配置写错要能被发现 |

## 3. 怎么触发

两条入口，优先级：显式参数 > 消息前缀。

| 入口 | 例子 | 场景 |
|---|---|---|
| 请求字段 | `POST /conversations/{id}/messages` `{"content": "...", "skill": "study-plan"}` | 前端做"选技能"下拉时 |
| 消息前缀 | `/study-plan 帮我排这周` | 现在就能用；CLI / 评测同义入口 |

前端（2026-12-08 已接）：
- 输入框打 `/` 弹出技能菜单（名字 + 描述，↑↓ 选择、Enter 插入）——**这是主入口，始终可用**；
- 「技能」按钮**只在技能 ≥2 个时出现**：一个技能不值得占一个按钮位，界面看着像没做完；
- 选中后把 `/技能名 ` **插进正文**（不是另存一个隐藏字段）——回看/刷新/评测看到的都是同一份真相；
- 后端推 `skill` 事件后，消息头上显示 `✦ study-plan` 标记，告诉用户"这轮工具被收窄了"。

未知技能**不回落**：`SkillNotFound`（`SKILL_NOT_FOUND`）会作为 SSE `error` 事件推给前端；
技能文件存在但坏了 → `SKILL_INVALID` 并带上具体原因。两者分开报，排查方向完全不同。

`GET /skills` 返回可用技能的名字/描述/版本，以及加载失败的技能及原因。

## 4. 生效路径（为什么这样设计）

```
chat_stream(skill=...)
   └─ 解析技能名 → SkillSpec（未知就抛）
   └─ state["skill"] = "study-plan"       ← 名字存 state，不存 ctx
        └─ dispatch → chat_model
             ├─ react_system(): 技能指令插进系统提示 + 工具目录按白名单收窄
             └─ 决策校验: 只有白名单内的 tool 才会进 ToolNode
```

三条设计取舍：

1. **技能名存 `ChatState.skill`，不存 `AgentContext`。**
   `resume`（用户在确认卡上点"确认"）**不经过 `dispatch`**，只有 checkpoint 里的 state 会留下来。
   存 ctx 的话，点完确认白名单就失效了 —— 这是"看起来生效、其实只在第一步生效"的典型坑。
2. **不再新增节点、不改图形状。** 技能是运行时数据（`state.skill`），不是第二张图。
3. **白名单在决策层拦，不在工具层拦。**
   `chat_model` 看到模型选了白名单外的工具 → 记 `accept_failures` 并走 `fallback`，
   不给 ToolNode 执行的机会；同时系统提示里已经写明"本技能只允许用这些工具"，避免模型反复试。

## 5. 新增一个技能（五步）

1. 建 `skills/<名字>/SKILL.md`，`name` 与目录名一致；
2. 写清"什么时候用"（description）+ 步骤（正文），正文里出现工具名要写成**当前真实工具名**；
3. `allowed-tools` 只列这个流程真正需要的工具 —— 白名单越窄，越不容易跑偏；
4. 跑 `.venv/Scripts/python.exe scripts/precheck/check_skills.py`；
5. 重启服务（技能表进程内缓存，不做热重载 —— 和提示词一样，改了要重启才生效）。

## 6. 现在有哪些技能

| 技能 | 用途 | 白名单 |
|---|---|---|
| `study-plan` | 排学习计划（1~31 天，按天） | `list_spaces` `get_study_stats` `list_plans` `search_notes` `save_plan` `delete_plan` |
| `mistake-review` | 错题复盘：按知识点聚类 → 重练顺序 →（可选）出题或落计划 | `review_mistakes` `search_notes` `create_questions` `get_study_stats` `list_plans` `save_plan` |

## 7. 不做的事（有触发条件再说）

| 不做 | 原因 | 什么时候该做 |
|---|---|---|
| 热重载（改 md 立即生效） | 技能是随代码分发的资产，热重载会让"线上行为"和"仓库版本"对不上 | 用户开始自己写技能、且不重启服务时 |
| 技能里执行脚本（`scripts/`） | 现在是"纯文本 + 白名单"，没有代码执行面 | 见下 |
| 模型自动选技能（按 description 判断） | 自动选错比不选更糟，且评测还没覆盖 | 技能数 >5，且有评测集能量"选对率"时 |

**关于"技能带脚本"（这是技能能否"真干活"的分水岭）**：

业界（Claude Code / Codex / Gemini CLI）的技能都能带 `scripts/`，所以它们的技能能"做事"；我们只能"换流程"。
但上脚本不是加个目录那么简单，前置条件是三件**同时**具备：

1. **沙箱**：限定目录、无网络/限网络、CPU/内存/超时上限；
2. **consent**：激活技能前告诉用户"这个技能会跑脚本、能访问哪个目录"（Gemini 的做法）；
3. **审计**：每次执行留痕（命令、退出码、耗时），否则出事查不到。

触发条件：出现一个"必须跑脚本才算完成"的真实技能（例如批量转换课程 PDF），
且上面三项里至少沙箱与 consent 已经落地。在那之前，技能只做"指令 + 收窄工具"。

> 前端选择器已做（2026-12-08）：输入框 `/` 菜单 + 「技能」按钮（≥2 个技能才显示）+ 消息头标记，见 §3。

## 8. 变更记录

| 版本 | 日期 | 改了什么 |
|---|---|---|
| v0.1.0 | 2026-12-08 | 首版：`SKILL.md` 规范（对齐 agentskills.io）、loader/registry/apply、`study-plan` 技能、`state.skill` 生效链、`GET /skills`、`/技能名` 前缀、precheck 14 条、单测 38 条 |
| v0.1.1 | 2026-12-08 | **前端补齐**：`SkillMenu.vue` + 输入框 `/` 快捷 + 「技能」按钮 + 消息头技能标记；SSE 增 `skill` 事件（chat 与 resume 都推）；`df_message.meta.skill` 两侧落库；e2e `skills.spec.js` 2 条（mock API，不依赖后端） |
| v0.1.2 | 2026-12-08 | **第二个技能 `mistake-review`**（错题聚类 → 重练顺序）+ 新工具 `review_mistakes`；按钮改为**技能 ≥2 才显示**（`/` 不受影响）；e2e 补第 3 条（单技能时按钮不出现、`/` 仍可用）；§7 补"为什么暂不做脚本执行"的判断依据 |