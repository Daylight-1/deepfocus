# DeepFocus · Agent 层设计（工具契约）

> 版本 **v0.1**（2026-11-25）。只写 `API.md` / `ARCH.md` 里**还没定**的"工具层"：
> 四个工具的入参/返回/错误码、工具怎么拿到用户身份和数据库、tool loop 与中断的落地形状、工具调用的评测口径。
>
> **已经在别处定死的，本文件不重复、不修改：**
> - 接口契约（`/plans/generate` / `confirm` / `current`、SSE 事件类型）：`API.md` v3.19 §2
> - `df_study_plan` 表结构：`API.md` §5.2
> - 中断怎么落到 HTTP、`thread_id` 语义：`ARCH.md` §4.2 / §4.3、ADR-007
> - 检索为什么放在图外：ADR-011
>
> 本阶段做到哪了看记忆库 `STATUS.md`；不做什么看 `ARCH.md` §10。

---

## 1. 目标与边界

### 1.1 这一阶段要做什么

一句话：**让模型自己决定"查什么、查几次、什么时候停"，把「生成一周计划 → 用户确认或改 → 落库生效」这条闭环跑通**。

闭环拆成四步（对应 `STATUS.md`）：

| 步 | 内容 | 完成标志 |
|---|---|---|
| 1 | 4 个工具（schema + 对应表 + 每条一个单测） | 本文件 §3 的契约全部有实现和测试 |
| 2 | 图里加 tool loop + `interrupt`；**检索从"前置流程"改成"模型可调用的工具"** | 能跑「提问 → 选工具 → 回填 → 回答」，且"你好"这种话不触发检索（§12） |
| 3 | 计划接口 `generate` / `confirm` / `current` | 前端计划页可用（契约已在 `API.md` §2） |
| 4 | Agent 评测集（工具选择准确率 / 任务完成率） | 有基线数字 |

### 1.1.1 本阶段"不草草带过"的判据（七条硬指标）

> 这一段是给"这算不算真 Agent"划线的。任何一条做不到，这一阶段就等于只把 RAG 换了个包装。

| # | 能力 | 怎么算做到 | 在哪验 |
|---|---|---|---|
| 1 | **自主决策** | 同一句话，模型可能查 0 次、1 次、3 次工具；**没有任何写死的调用顺序** | 评测集里同 topic 的 tool 序列不固定 |
| 2 | **多步执行** | 第 1 次工具的结果**改变**第 2 次的参数（不是并行查完就拼答案） | `df_trace` 里 `tool_round ≥ 2` 的题占比 |
| 3 | **人在环** | `interrupt` → 用户提意见 → `resume`，**改完的结果确实不一样** | `confirm(action=revise)` 的回归测试 |
| 4 | **状态持久化** | 断开 / 重启后能接着跑（checkpoint，`thread_id = conversation_id`） | 同一 thread 二次 `ainvoke` 不丢上下文 |
| 5 | **失败重规划** | 工具 `degraded` 后，模型换参数重试或改换工具，**而不是整轮 500** | 注入降级的 e2e |
| 6 | **可观测可评测** | 每次调用有 trace；能算工具选择准确率 / 任务完成率 | `df_trace(kind='tool')` + `eval/agent/` |
| 7 | **权限最小化** | 工具 schema 里没有 `user_id`；写工具必须经用户确认 | 单测断言 `tool_call_schema` |

### 1.2 不做的事：分两类，别混成一锅

> ⚠️ 第一版把这五条平铺成"明确不做"，读起来像是在回避 Agent 的硬骨头。这是写法问题，重写如下。

**A. 硬边界 —— 做了就是事故，没有触发条件**

| 不做 | 为什么 |
|---|---|
| ❌ 让模型自己拼 SQL / 自己选表 | 注入面 + 不可控；工具是唯一数据入口 |
| ❌ 计划以外的写操作（改打卡、删文档） | 写操作必须有明确授权面；本期只有"计划"这一个 |
| ❌ 工具入参带 `user_id` | 上下文注入，模型不许伪造身份（对照 11-24 删掉的 `X-User-Id`） |
| ❌ 无上限的 tool loop | 4 轮砍断，否则成本和延迟都不可控（`ToolCallLimit` 的教训，见你笔记 `10_调用次数上限`） |

**B. 现在不做，但有明确触发条件（不是"永远不做"）**

| 能力 | 现在不做的理由 | 什么时候该上 |
|---|---|---|
| 多智能体 / 子图编排 | 单人学习助手里，**没有一个子任务需要"独立的上下文 + 独立的决策权"**；硬上会变成"为了画图而画图"，面试一问"为什么不是一个 agent"就穿 | 出现两个角色需要**各自长上下文**且**互不信任**时（如"计划生成"与"复盘审计"要各自读几十份笔记） |
| 长期记忆（`PostgresStore` 语义检索） | 现在跨会话要记的是**用户画像/偏好**（目标岗位、每周可投入时长、偏弱的科目），一张表 + 明确字段就够；向量记忆解决的是"模糊回忆" | 用户开始问"我上个月纠结过的那个概念"这类**模糊回忆**，且画像表答不了 |
| MCP / 工具自动发现 | MCP 的价值是**接第三方工具生态**；本项目 5 个工具全是自己写的，没有第三方可接 | 要接日历 / Notion / GitHub 这类外部服务时 |
| 上传转异步 / 任务队列 | 已有 ADR-009 的结论 | 单次处理 > 60s |

### 1.3 为什么用工具 —— 以及这件事真正的分量

表面理由三条：**可测**（普通 async 函数，Mock 掉就能单测）、**上下文可控**（81 篇笔记 / 1431 chunks 不可能全进 prompt）、**留痕**（每次调用写 `df_trace(kind='tool')`）。

但真正的原因是第四条，也是这一阶段最值钱的一条：

> ⭐ **把「检索」从"回答前必跑的固定流程"降级为"模型可以自己决定要不要用的能力"。**
> 固定流程的 RAG 不叫 Agent —— 它只是把检索结果塞进 prompt 的模板引擎。
> 详见 §12（这也是本文件与 ADR-011 的交接点）。

---

## 2. 施工前要对齐的现状（2026-11-25 核过）

| 位置 | 现状 | 与本文件的关系 |
|---|---|---|
| `agent/graph.py` | 单节点直通：`START → call_model → END` | 第 2 步要加 tool loop 与条件路由 |
| `agent/state.py` | `MessagesState` + `retrieved: list[dict]` | 要加 `mode` / `tool_round` / `draft` 等字段 |
| `agent/runtime.py` | 图**编译一次**挂 `runtime.graph`，`AsyncPostgresSaver` 做 checkpointer | 工具必须每请求可换，不能编译进图（见 §4） |
| `services/conversation_service.py::chat_stream` | 检索在图外做，`retrieved` 随 state 传入（ADR-011） | 工具走同一套注入思路 |
| `models/plan.py` | **整份被注释**，`df_study_plan` 尚未建 | 第 1 步要补模型 + 迁移 |
| `migrations/versions/` | 8 个迁移，最新 HEAD `09ad02c8802a`（df_user） | 新迁移 `down_revision = 09ad02c8802a` |
| `df_trace.kind` | 枚举里已有 `tool`（`models/trace.py`） | 工具调用直接落这张表，不新建表 |
| `docs/API.md` §2 | 三个计划接口契约已定 | 第 3 步照它实现，别改契约 |
| `tests/unit/` | 8 个测试文件，全是评测逻辑单测；业务/工具层 0 条 | 第 1 步的 4 条测试是这一层的第一批 |

---

## 3. 四个工具契约

### 3.0 统一约定（四个工具都遵守）

**① 命名**：`snake_case` 动词开头，模型靠名字 + description 选工具，**名字里不要出现内部术语**（`df_`、`repo`、`service`）。

**② 身份**：`user_id` **绝不出现在任何工具的入参 schema 里**。身份由 `ToolBox` 注入（§4）。
> 这不是洁癖：让模型传 `user_id`，等于把 11-24 删掉的 `X-User-Id` 后门换个地方复活。

**③ 返回**：所有工具返回一个 JSON 对象，**必须带 `status` 字段**，四态：

| status | 含义 | 模型该怎么办 |
|---|---|---|
| `ok` | 成功，有数据 | 正常使用 |
| `empty` | 查成功但没数据（笔记里确实没有 / 这段时间没打卡） | 先说明"笔记里没有"；**通识可以用**，但必须标明「这是通用知识、不是你的笔记内容」，且不挂笔记来源 |
| `degraded` | 查失败（embedding 超时、DB 抖动） | 告诉用户"查不到，可能是服务问题"，**不要说"你没学过"** |
| `denied` | 参数/权限不合法（如 `days` 越界、`subject` 不是该用户的科目） | 换个参数重试或放弃 |

> ⚠️ **`empty` 和 `degraded` 必须分开**——这是检索层已经付过学费的教训（`ARCH.md` §11 三态表、`PITFALLS.md` #17）。混在一起，模型会把"服务挂了"说成"你没学过这个"，比 500 更伤。

**④ 预算**：单次工具返回给模型的 JSON **不超过 6 KB**（约 3000 个汉字），超了截断并在结果里标 `"truncated": true`。
> 理由：`RAG_SECTION_EXPAND` 已经把上下文推到平均 8.25 条 / 3183 字符；工具再各自塞几千字，tool loop 第二轮就会超模型窗口，且成本和延迟一起涨。

**⑤ 错误码**：**code 的唯一定义处是 `core/exceptions.py`**（`ToolError` 一族：`ToolArgsInvalid` / `RetrievalDegraded` / `DbUnavailable` / `PlanConflict` / `ToolDisabled`）。本表只说明「模型遇到它该不该重试」，**不重复 code 字符串**——两处定义迟早对不上：

| code | 何时 | retryable |
|---|---|---|
| `TOOL_ARGS_INVALID` | 参数不合法（类型、越界） | 否（模型改参数） |
| `SPACE_NOT_FOUND` | 计划里的 `subject` 不是用户的科目之一（没有同名空间） | 否 |
| `RETRIEVAL_DEGRADED` | 检索抛异常 | 是 |
| `DB_UNAVAILABLE` | 数据库异常 | 是 |
| `PLAN_CONFLICT` | 同周计划状态冲突 | 否 |
| `TOOL_DISABLED` | 该工具在当前模式不可用（如 chat 模式不许写计划） | 否 |

### 3.1 `search_notes` ⭐ 主力工具

| 项 | 内容 |
|---|---|
| 做什么 | 在**用户自己的笔记**里做向量检索（含精排与按节回填），返回证据片段 |
| 对应表 | `df_document_chunk`（+ 回填读同表兄弟块） |
| 对应实现 | `services/rag/rerank.py::search_reranked`（`RAG_RERANK=1` 时）/ 否则 `services/rag/retrieval.py::search`；回填 `backfill_sections` |
| 读写 | 只读 |
| 幂等 | 天然幂等 |

**入参**

| 参数 | 类型 | 必填 | 约束 | 说明 |
|---|---|---|---|---|
| `query` | string | ✅ | 1~200 字 | 检索式。**用名词短语，不要用整句提问** |
| `top_k` | int | — | 1~8，默认 6 | 模型想多要几条；**上限 8 是硬截断**，不是建议 |

> ⚠️ **没有 `space_id`（v0.2.0 删掉，2026-11-25 核过表结构）**：
> 第一版写了 `space_id` 过滤，**实现不了**——`df_document_chunk` / `df_document` 只有 `user_id` + `source_name`，
> **没有空间维度**（`API.md` v3.10 已作废"资料按空间存"的 §4.9：同一份资料按空间会有多份副本）。
> 打卡表 `df_study_record.subject` 是"对应空间名"的**字符串**，不是外键，空间改名就断。
> 一个实现不了的参数比没有参数更糟：模型会传，服务端只能忽略，用户看到的是"没检索到"，却查不出原因——**静默失败**。
> 真需要限定范围时，正确的维度是 `source_name`（用户的"就是《子图》那篇"），不是空间。

**返回**

```json
{
  "status": "ok",
  "count": 3,
  "chunks": [
    {
      "chunk_id": 10231,
      "source_name": "12.子图.md",
      "heading": "12 > 子图与父图",
      "score": 0.83,
      "content": "……（单个片段截断到 800 字）"
    }
  ],
  "truncated": false,
  "hint": "证据来自用户的笔记，回答要标来源；如果某段像是半句话、缺上文，用 fetch_chunk_context 展开它"
}
```

**设计要点**

1. `top_k` 默认 6 是**实测口径**：k=4 会漏第 5 名的锚点（`DECISIONS.md` 11-21）。
2. **`content` 必须带**：模型要能读出答案才能引用；但每条截断 800 字，理由是回填后的单块平均 386 字、最长块接近 2 KB，6 条全文就能吃掉一半预算。
3. `score` 给模型看是**给"多确定"的语气用的**，不是让它做数学；低于 0.5 的块检索层已经滤掉了（`min_score`）。
4. **不再自动回填（D6 已定）**：本工具只返回 top-k 原始命中，**不做**无条件按节回填；片段不够时由模型自己调 `fetch_chunk_context`（§3.4）。回填从"机制"变成"选择"，这条路径上 `RAG_SECTION_EXPAND` 默认关。
5. 检索抛异常 → `{"status":"degraded","error":{"code":"RETRIEVAL_DEGRADED"}}`，**不要返回空列表冒充 empty**。

### 3.2 `get_study_stats` — 计划的依据

| 项 | 内容 |
|---|---|
| 做什么 | 读最近 N 天的打卡聚合（总时长 / 活跃天数 / 连续天数 / 分主题） |
| 对应表 | `df_study_record` |
| 对应实现 | `services/checkin_service.py::get_checkins(db, user_id, days)` |
| 读写 | 只读 |

**入参**

| 参数 | 类型 | 必填 | 约束 | 说明 |
|---|---|---|---|---|
| `days` | int | — | 1~90，默认 28 | 往前看多少天 |

> ⚠️ **不用 `start_date` / `end_date`**：`get_checkins` 的签名就是 `days`，改成日期区间要动服务层和现有接口。计划生成要的是"最近投入趋势"，`days` 语义足够；`week_start` 由计划侧处理，不进这个工具。

**返回**

```json
{
  "status": "ok",
  "days": 28,
  "total_minutes": 1860,
  "days_active": 17,
  "streak": 4,
  "by_subject": [{"subject": "LangGraph", "minutes": 640}, {"subject": "MySQL", "minutes": 320}],
  "by_date": [{"date": "2026-11-01", "minutes": 90}]
}
```

**设计要点**

1. **只返回聚合，不返回逐条记录**。`get_checkins` 返回的 `records` 是天级明细，90 天能到几百行——模型不需要"11 月 3 日 19:07 打卡 45 分钟"这种颗粒度，需要的是"哪个主题投入少"。
2. `by_date` 保留但**只给最近 14 天**：模型要看出"周末有没有空"这类规律，全靠它；再长的历史压缩成 `by_subject` 就够。
3. `streak` 直接透传服务层算好的值——**不要在工具里重算**，两处算法迟早不一致。
4. 一条记录都没有 → `{"status":"empty","days":28}`，并给 hint："该用户最近 N 天没有打卡记录，不要编造他的学习情况"。

### 3.3 `list_spaces` — 提供"用户有哪些科目"

| 项 | 内容 |
|---|---|
| 做什么 | 列出当前用户的学习空间（名称 + 文档数），**给模型一份"用户自己认可的科目清单"** |
| 对应表 | `df_space`（+ `df_document` 计数） |
| 对应实现 | `services/space_service.py::list_spaces`；文档数走 `document_repo` 聚合 |
| 读写 | 只读 |

**入参**：无。

**返回**

```json
{
  "status": "ok",
  "count": 3,
  "spaces": [{"space_id": 7, "name": "LangGraph"}, {"space_id": 8, "name": "MySQL"}],
  "notes_total": 32
}
```

> ⚠️ **没有 `document_count`（v0.3.2 删）**：和 `space_id` 是同一类错误——`df_document` 只有 `user_id` + `source_name`，
> **文档不挂在空间上**（`API.md` v3.10 的 §4.9 作废就是这个原因）。按空间统计笔记篇数必须靠"文件名猜科目"，猜错比不给更糟。
> 顶层的 `notes_total` 是真实的（`df_document` 按 `user_id` 计数），它只回答"这个用户一共有多少篇笔记"。

**设计要点**

1. **它的用途不是给检索加过滤**，而是让模型知道"用户把知识分成哪几门"：
   生成计划时 `subject` 必须取自这个清单（§3.4 会校验），否则模型会现编一个"算法"科目，用户看到一堆不存在的分类。
2. 它同时给 `get_study_stats.by_subject` 提供**对照系**：打卡里出现 `LangGraph`，模型才知道那是用户的一门课而不是随便一个词。
3. ⚠️ `space_id` 在这里**只是顺带返回**（空间相关接口要用），**不要**指望用它去过滤笔记——`df_document_chunk` 没有空间维度（见 §3.1 的 ⚠️）。
4. `name` 是 `varchar(12)`，很短，全列出来也不会撑爆上下文。
5. 空列表 → `{"status":"empty","spaces":[]}`，hint："用户还没建学习空间，生成计划时用打卡里出现过的 `subject` 就好"。

### 3.4 `fetch_chunk_context` — 第二级检索（D6 已定）

| 项 | 内容 |
|---|---|
| 做什么 | 给一个 `chunk_id`，把**同一节 / 相邻**的块捞回来（替代原来无差别的"按节回填"） |
| 对应表 | `df_document_chunk` |
| 对应实现 | `services/rag/retrieval.py::fetch_section_siblings` + `pick_section_siblings`（现成的，只是改成按需调用）；⚠️ **还需要新增** `document_chunk_repo.get_by_id(db, user_id, chunk_id)`——现有 repo 只有 `delete_by_source` / `insert_many` / `search_by_vector`，**查单块的方法不存在**。新增时必须带 `user_id` 过滤，否则模型编一个 id 就能展开别人的笔记（跨租户泄露） |
| 读写 | 只读 |
| 幂等 | 天然幂等 |

**入参**

| 参数 | 类型 | 必填 | 约束 | 说明 |
|---|---|---|---|---|
| `chunk_id` | int | ✅ | 必须来自 `search_notes` 的返回 | 要展开哪一块 |
| `window` | int | — | 0~2，默认 1 | 前后各取几块 |

**返回**

```json
{"status": "ok", "chunk_id": 10231, "count": 2,
 "chunks": [{"chunk_id": 10232, "source_name": "12.子图.md", "heading": "12 > 子图与父图",
             "score": 0.0, "backfilled": true, "content": "……"}]}
```

> ⚠️ **`source_name` / `score` / `backfilled` 三个字段是"引用展示"用的（v0.5.4 补，2026-11-26）**：
> 前端按 `source_name` 渲染卡片标题、按 `backfilled` 标「同节补充」。少了它们，展开的块只能被模型读到、
> **进不了 `sources` 列表**（表现为：回答里提到某段内容，引用列表里点不到它）。
> `score` 必须是 `0.0` **不能是 `None`** —— 前端 `round(c["score"], 2)` 遇到 `None` 会抛异常、整条 SSE 断在那一行（PITFALLS #8）。

**设计要点**

1. **两级检索是 `agentic-rag-for-dummies` 的核心设计**：第一次只给摘要 + 引用 id，模型判断"够不够答"再决定要不要展开。我们的目的是同一件事——**把"回填"从无条件机制变成模型的选择**。
2. ⚠️ **关掉无条件回填后，召回指标不变、连贯性会变**：回填块**不参与** Recall/MRR（`ARCH §11` 明确写着），所以 `chunkR@6 95.0%` 不受影响；但"连贯性 58.7%"和生成质量是靠回填撑起来的，必须重测。
3. `hint` 里要教模型什么时候用：「片段是半句话/缺上文时再调我，别一上来就展开」——这条写进 `search_notes` 的返回里更有效（D6 的 description 分工）。
4. 单次最多 4 块、每块截断 800 字：防止模型一次把整篇拉出来，把上下文预算吃光。

### 3.5 `create_study_plan` — 唯一的写工具

> ⚠️ **已被 §3.6 取代（2026-11-25，v0.4.0）**：单个 `create_study_plan` 拆成 Agent 的 3 个计划工具，
> 且业务规则移到 `services/plan_service.py`（前端和 Agent 共用）。本节保留，作为当时的契约记录。

| 项 | 内容 |
|---|---|
| 做什么 | 把**用户已确认**的一周计划落库生效 |
| 对应表 | `df_study_plan`（结构照 `API.md` §5.2，**不新增列**） |
| 对应实现 | `services/plan_service.py`（新文件，本阶段建） |
| 读写 | **写** |
| 幂等 | 幂等键 `(user_id, week_start)`；同周重复 approve = 旧记录 `superseded` + 新记录 `approved` |

**入参**

| 参数 | 类型 | 必填 | 约束 | 说明 |
|---|---|---|---|---|
| `week_start` | string | ✅ | `YYYY-MM-DD`，必须是周一 | 计划起始周 |
| `days` | array | ✅ | 1~7 项 | 每天的计划，结构同 `API.md` §2.2 的 `draft.days` |
| `note` | string | — | ≤120 字 | 汇总说明，如"总计 8.2 小时" |

`days[i]` 结构：

```json
{ "date": "2026-11-09", "dow": "周一",
  "items": [{"subject": "LangGraph", "minutes": 90, "reason": "中断章掌握一般，补一次"}] }
```

**返回**

```json
{"status": "ok", "plan_id": 42, "week_start": "2026-11-09", "superseded_plan_id": 39}
```

**设计要点**

1. **它不是"生成时用的"，是"确认后才用的"**。生成阶段模型产出的草案只活在 state 里；只有用户 approve 之后才调这个工具（或由 `plan_service` 直接落库，见 §7）。**模型不能自己决定落库**。
2. `subject` 必须是已经存在的空间名或 `by_subject` 里出现过的科目——**不校验的话，模型会现编一个 "算法" 科目**，用户看到一堆不存在的分类。校验失败返回 `TOOL_ARGS_INVALID`。
3. `minutes` 逐项 15~240、单日合计 ≤ 480：防止模型排出"一天 12 小时"这种计划，用户一看就关掉。
4. `superseded_plan_id` 明确回传，方便前端提示"已替换上周那份"，也方便 trace 对账。

### 3.6 计划工具：合并成 3 个 + 前后端共用一份 CRUD（v0.4.0，2026-11-25）

**为什么合并**：`create` 和 `update` 对模型来说几乎分不清（都是"把这周的安排存下来"），
两个工具的描述会互相打架，工具选择准确率直接下降。所以按"用户的心智"合并成 3 个：

| 工具 | 语义 | 实现 |
|---|---|---|
| `save_plan(week_start, days, note)` | 保存某一周的计划。**改数据 → 先 `interrupt` 硬停请用户确认**（2026-11-25 加，v0.5.1）；**同周已有生效计划就覆盖**（旧的转 `superseded`） | `PlanTools.save_plan` → `plan_repo.supersede_active` + `create` |
| `list_plans(limit=5)` | 查最近的计划（含历史版本，模型才知道"上一版长什么样"）。**只读，不打扰用户** | `PlanTools.list_plans` → `plan_repo.list_by_user` |
| `delete_plan(plan_id)` | 删掉一份。**删数据 → `interrupt` 硬停请用户确认** | `PlanTools.delete_plan` → `plan_repo.get_by_id` + `delete` |

**⭐ 确认策略（2026-11-25 用户定，v0.5.1）**：**只读工具一律不打扰用户；改数据（`save_plan`）和删数据（`delete_plan`）都必须确认**。
只读的是 `search_notes` / `fetch_chunk_context` / `get_study_stats` / `list_spaces` / `list_plans`。

**⭐ `thread_id` 不再留空洞（v0.5.2）**：`df_study_plan.thread_id` 以前在 `PlanTools.save_plan` 里写死 `None`，
注释写着"由接线层补"——**没人补**。现在工具从 `runtime.config["configurable"]["thread_id"]` 取
（`_thread_id_from`，取不到返回 `None` 不抛），**绝不进 schema**（模型会瞎填），透传给 `plan_repo.create`。
实测（真库）：中断前 `df_study_plan` 0 行 → 确认后 1 行，`thread_id='spike-thread-verify'`、`status='approved'`。

**为什么确认用 `interrupt`，而不是让模型"问一句再存/再删"**：

- 让模型问 → 是**软约束**：它可能觉得"用户既然这么说了，就是同意了"，直接调
- `interrupt` → 是**硬停**：图停在这里，没有用户回话就永远不往下走

实测（本机 langgraph 1.2.19，`ToolNode` 里执行的工具内部调 `interrupt` 可行，`tests/unit/test_agent_tools.py` 六条覆盖）：

| 动作 | 结果 |
|---|---|
| 首次 `ainvoke` | 返回 `__interrupt__`，载荷：删除 `{action:"delete_plan", plan_id, question}`；保存 `{action:"save_plan", week_start, question, draft}` |
| `Command(resume=True)` | 工具继续执行 → 保存 `{"status":"ok","plan_id":…}`；删除 `{"status":"ok","deleted":true}` |
| `Command(resume=False)` | 返回 `{"status":"denied","error":{"code":"USER_CANCELLED"}}`，**一行都没写/没删** |

> ⚠️ **坑（实测踩到）**：`resume` 时必须**再次传 `context`**。
> `ainvoke(Command(resume=True), config, context=ctx)` —— 中断不保存上下文，
> 只传 `config` 的话工具里 `runtime.context` 是 `None`，报
> `AttributeError: 'NoneType' object has no attribute 'plan_tools'`，而且会被 ToolNode 抛成整轮失败。
> 接线时 `chat_stream` / `confirm` 两个入口都要记得传。

**⭐ 一套数据库 CRUD，两个独立服务**（2026-11-25 用户定稿，v0.4.1 修正）：

```
前端 /plans 接口（api/v1/plans.py）─→ services/plan_service.py ─┐
                                                                ├─→ repositories/plan_repo.py ─→ df_study_plan
Agent 计划工具（services/agent/toolbox/plan.py）───────────────────┘
```

- **共享点是 `plan_repo`（数据库 CRUD），不是 service**：两条链各自的事务、各自的规则、各自的三态
- Agent 侧是**独立的一份服务层**（`PlanTools`），只认 repo，不调 `plan_service`
- 唯一必须共享的不变量（"一个用户一周只能有一份生效计划"）沉到了**数据库层**：
  部分唯一索引 + `plan_repo.supersede_active`
- 不这么做的后果：Agent 写进去的计划前端改不了；或者两边对"同周重复保存"处理不一样

> ⚠️ v0.4.0 我一度写成"两条路都调 `plan_service`"，被纠正——那样 Agent 的工具会反向依赖用户侧业务规则，
> 改一处影响两条链。**共享下沉到数据层，上层各自独立**才是对的。

**⚠️ 修正 §3.5 第 2 条：不再硬校验 `subject` 必须是已有科目。**
理由：用户可能就是要**开始学一门新科目**（"我下周想加算法"），硬校验会把合法需求挡掉。
改为：`subject` 只校验格式（1~50 字），由提示词引导模型优先用已有科目名。
**这条改动的教训**：把"防模型瞎编"写成"禁止新东西"，是把产品需求当成了技术洁癖。

---

## 4. 工具怎么拿到身份和数据库 ⭐ 本节是硬约束

### 4.1 问题

`ARCH.md` §3 的铁律：**`agent/` 不许 import `fastapi`、不许碰 DB session**。
但工具要查库。如果节点里 `async with SessionLocal()`，图就不能脱离 FastAPI 单跑，单测也得起库——ADR-011 已经为"检索"定过这条规矩，工具层照抄。

### 4.2 方案：`ToolBox` 走 LangGraph 的 `context` 通道

```
services/agent/toolbox/      ← 唯一碰 DB 的地方（包：base/notes/study/plan）（组合现有 service/repo）
      ▲
      │ 每请求构造一次，作为 context 传进图
      │
agent/tools/              ← 只做 schema + 参数校验（包：notes/study/plan） + 调 toolbox + 三态包装
      ▲
      │ runtime.context.toolbox
      │
agent/graph.py           ← 只认识"有工具可调"，不认识 SQLAlchemy
```

```python
# services/agent/toolbox/（包，示意）
class ToolBox:
    # ⭐ 持 session 工厂，不持 session（2026-11-26 改，理由见下方「⚠️ 为什么是工厂不是 session」）
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], user_id: int) -> None:
        self._session_factory, self._user_id = session_factory, user_id

    @asynccontextmanager
    async def _session(self):
        async with self._session_factory() as db:   # 一次工具调用一个 session
            yield db

    async def search_notes(self, query, top_k=6) -> dict:
        async with self._session() as db:
            ...                                     # 用完即还，不跨调用共享
```

> ⚠️ **为什么是工厂不是 session（2026-11-26，真机踩过）**：`ToolNode` 用 `asyncio.gather` **并发**跑同一批
> `tool_calls`，而 `AsyncSession` 不是并发安全的。以前把 `chat_stream` 的请求级 session 塞进 ToolBox，
> 一轮里 3 个工具就有 2 个报 `InvalidRequestError: This session is provisioning a new connection;
> concurrent operations are not permitted`，被包装成 `degraded`，用户看到的是"数据库连接异常"。
> 改法：**每个工具调用自己 `async with self._session()`**，用完还池 —— 并发工具各用各的连接。
> 只加锁串行也能修（我们先用锁验证过），但会牺牲并行、且延迟叠加；工厂是"谁并发谁自己开"的正解。
> 注意范围：**只有工具层这样做**；HTTP 路由/service 那条串行链路仍然用 `Depends(get_db)` 的请求级 session。

```python
# agent/context.py —— ⭐ 图级上下文，编译一次、每请求不同
from dataclasses import dataclass
from typing import Any


@dataclass
class AgentContext:
    user_id: int
    toolbox: Any   # ← 为什么是 Any，见下面「⚠️ toolbox 只能是 Any」
```

```python
# agent/tools/（包，示意）
from langgraph.prebuilt import ToolRuntime

@tool
async def search_notes(query: str, top_k: int = 6, *, runtime: ToolRuntime[AgentContext]) -> dict:
    """在用户自己的学习笔记里检索……（description 见 §3.1）"""
    return await runtime.context.toolbox.search_notes(query, top_k)
```

调用方（`chat_stream` / 将来的 `plan_service`）：

```python
config = {"configurable": {"thread_id": str(conversation_id)}, "recursion_limit": 22}
ctx = AgentContext(
    user_id=user_id,
    toolbox=ToolBox(SessionLocal, user_id, telemetry=make_tool_trace_writer(user_id)),  # 传工厂，不传 session
)
await runtime.graph.ainvoke(state, config, context=ctx)
```

> ⭐ **为什么用 `context` 而不是 `config["configurable"]`（2026-11-25 实测后改）**：
> LangGraph 1.2 起 `context` 是一等公民 —— `StateGraph(..., context_schema=AgentContext)` 编译一次，
> 每次 `ainvoke(..., context=ctx)` 传入，节点里 `runtime.context` 拿到的就是**带类型的对象**；
> 工具里 `runtime.context` 同理（`ToolRuntime` 的 auto-inject）。
> 好处三条：① 类型检查拦得住写错的字段；② `configurable` 只留给 `thread_id` 这类框架自己读的键，不与业务对象混住；
> ③ 测图时可以塞一个假 context，不用伪造 config。
>
> 实测依据（本机 langgraph 1.2.19）：`ToolRuntime` 字段 = `state / context / config / stream_writer / tool_call_id / store / tools / execution_info / server_info`；
> 带 `runtime: ToolRuntime[Ctx]` 参数的工具，模型侧 schema 只有业务参数（`runtime` 被自动剥掉）。

> ⚠️ **`toolbox` 只能是 `Any`，不能标 `ToolBox`（2026-11-25 实测，四种写法只有一种活）**：
> `tool_call_schema` 会调 `full_schema.model_rebuild()`，把 `ToolRuntime[AgentContext]` 里嵌套的类型**全部解析一遍**。
> 于是：① `toolbox: "ToolBox"` 前向引用 → `PydanticUndefinedAnnotation: name 'ToolBox' is not defined`；
> ② 在 `agent/context.py` 里 `import ToolBox` → `services/agent/toolbox/` 会连带 import `sqlalchemy` 的 `AsyncSession`，
> 违反「`agent/` 不碰 DB」（§3 / ADR-011）；③ 用 `typing.Protocol` 换掉 → **装饰器那一刻就炸**（pydantic 不给 Protocol 生成 schema）。
> 所以字段类型是 `Any`，真正的类型约束靠 `ToolBox` 自己的定义 + `tests/unit` 里的 `FakeToolBox` 兜。
> 这不是偷懒：**跨层依赖会在框架的类型注解这一层被翻出来**，正好说明这条分层是硬的。

### 4.3 四条不可违的规矩

1. **`user_id` 只能从 `ToolBox` 来**，不进 schema、不进 prompt、不让模型传。
2. **`agent/` 不 import `sqlalchemy`、不建 session、不 `commit`** —— 要写库就让 toolbox 去做。
3. **工具内不 `commit`**：事务边界归 `services/`（写工具的提交由 `plan_service` 在 approve 流程里统一做）。
4. ⭐ **入口必须断言 `context`**：`context` 或 `context.toolbox` 为空时**直接 `raise`**，不许静默降级——否则工具会在运行到一半时才炸，且报错点离真正的原因（调用方漏传）很远（§12.4）。

### 4.4 为什么不直接把 service 函数当工具注册

`space_service.list_spaces` 之类的签名是 `(db, user_id, ...)`，直接注册等于把 `db` 和 `user_id` 暴露给模型去填——既违反第 1 条，也让 `tool_calls` 的 JSON 结构不可控。加一层 `ToolBox` 后，工具 schema 里只有**业务参数**，模型看得懂、也伪造不了身份。

---

## 5. 图的构建方案（v0.5.0，2026-11-25 重制定）

> **为什么整节重写**：旧版 §5 画的是「START 按 `mode` 条件分叉 → clarify → call_model → llm_plan → draft → await_approval」，
> 与 v0.4.3 已定的两条硬决策直接冲突：① **形状固定**、路由交给 `Command`；② 用户明确否掉"条件建图"
> （`if TOOL_MODE` 造两张形状不同的图 = 两张图共用一份代码，加模式必继续分叉）。
> 第二个问题更实际：旧版要先造 `draft` 节点 + `draft` 状态字段，而 v0.4.0 已把计划工具合成 3 个 ——
> **草案就是 `save_plan` 的入参**，state 里再存一份只会和工具参数两处漂移。
>
> 本节按本机实装的 **langgraph 1.2.19 / langchain 1.5.2 实测重画**（16 条断言全通过，见 §5.9 末尾的 spike），
> 是**写代码的唯一依据**；旧版形状作废，不要再按它写。

### 5.1 形状：一张图、7 个节点、只有 2 条静态边

```
                     dispatch
                    ╱        ╲   Command，按 state["mode"]
          chat_model          plan_model
                ╲                ╱
      (无 tool_calls → END)     │ (有 tool_calls)
                ╲                ╱
                   approval            ← 全图唯一中断点（写操作之前）
                       │ approve / edit
                       ▼
                     tools
                       │ 静态边
                       ▼
                  after_tools ──(轮次 ≥ 4 或 剩余步数 ≤ 2)──→ fallback → END
                       │
                       └─(Command)→ chat_model / plan_model
```

**边表（8 条，其中 6 条是 `Command`）**

| # | 从 | 到 | 机制 | 条件 |
|---|---|---|---|---|
| 1 | `START` | `dispatch` | 静态边 | 恒定 |
| 2 | `dispatch` | `chat_model` / `plan_model` | `Command(goto=)` | `state["mode"]` |
| 3 | `chat_model` | `approval` / `END` | `Command(goto=)` | 最后一条 `AIMessage` 有没有 `tool_calls` |
| 4 | `plan_model` | `approval` / `END` | `Command(goto=)` | 同上 |
| 5 | `approval` | `tools` / `chat_model` / `plan_model` | `Command(goto=)` | 批准 → `tools`；拒绝 → 回模型重排 |
| 6 | `tools` | `after_tools` | 静态边 | 恒定 |
| 7 | `after_tools` | `chat_model` / `plan_model` / `fallback` | `Command(goto=)` | 预算内回模型；超预算去 `fallback` |
| 8 | `fallback` | `END` | `Command(goto=)` | 恒定 |

> ⭐ **"形状固定"的判据**：`build_graph` 里只许有 `add_edge(START,"dispatch")` 和 `add_edge("tools","after_tools")`
> 两句 `add_edge`，**别的静态边一条都不许加**。以后加澄清、压缩、评审，只改节点内部或 `Command` 的目标，骨架不动。
>
> ⚠️ **反例（ADR-007 记的）**：把 Plan 做成第二张图、却共用 conversation 的 `thread_id` —— 两张 state 结构不同的图
> 往同一个 thread 写 checkpoint，channel 互相覆盖，状态错乱。**工具只能在这唯一一张图里。**
> 另：**不要静态边和 `Command` 混用**——实测**编译不报错，两个目标都会被执行**
> （spike A15：节点 `goto="b_node"` 同时又 `add_edge("a_node", "c_node")`，结果 `b`、`c` 都跑了），
> 等于悄悄多跑一个分支，比报错难查得多。

### 5.2 状态：`ChatState` 七个字段，每个只由一个地方写

| 字段 | 类型 | 谁写 | 生命周期 | 干什么 |
|---|---|---|---|---|
| `messages` | `MessagesState` 自带 | 模型节点 / `fallback` | 跨轮累积 | 对话唯一真相 |
| `mode` | `"chat"` / `"plan"` | **调用方**（进图时传） | 整轮 | `dispatch` 路由；`after_tools` 决定回哪个模型 |
| `retrieved` | `list[dict]` | 调用方（仅 `RAG_PREPASS=1`） | 整轮 | 预取模式拼 prompt；工具模式下为空 |
| `tool_rounds` | `int` | `dispatch` 清零、`after_tools` 累加 | 每轮清零 | 产品预算（4 轮）+ 评测统计 |
| `remaining_steps` | `RemainingSteps` | **框架托管**（只读） | 自动递减 | 安全预算，防撞 `recursion_limit` 抛异常 |
| `cited_chunks` | `list[dict]` | `after_tools` 去重追加、`dispatch` 清零 | 每轮清零 | `sources` 方案 A 的取数来源 |
| `revision_round` | `int` | `approval` | 每轮清零 | `pending_approval.revision_round` |

**⭐ 不新增 `draft` 字段**：草案 = `save_plan` 的 `args`，`approval` 直接从最后一条 `AIMessage` 的 `tool_calls` 里取。
`API.md` §2.4 要求草案不落表——它本来就不落表，也就没必要在 state 里另存一份。

**⭐ `dispatch` 负责每轮复位**：`tool_rounds=0`、`cited_chunks=[]`、`revision_round=0`。
不复位会怎样：checkpoint 一直活着，`cited_chunks` 跨轮累积，第二次回答会把上一轮的引用一起推给前端。

> ⚠️ **但 `messages` 是跨轮累积的**：复位只清 `cited_chunks`，清不掉历史里的 `ToolMessage`。
> 所以 `after_tools` 收引用必须用 `_current_turn(state["messages"])`（最后一条 `HumanMessage` 之后）只取本轮，
> 否则第二轮会把上一轮的块重新捞回来（实测 `[11]` → 第二轮的 `[11, 12]`）。

**⭐ `resume` 不要传 `state`**：只 `ainvoke(Command(resume=...), config, context=ctx)`。
带上 `state` 会把 `mode` 和计数器覆盖回去——`resume` 是从断点续，不该重新初始化。

### 5.3 节点规格（骨架，`agent/nodes.py`）

```python
from typing import Literal

from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

# 需要人确认的写工具。⭐ 2026-11-25 用户定：确认**已经落在工具层**（save_plan / delete_plan 各自 interrupt），
# 所以这里先留空——不要在 approval 里再拦一次，用户会被问两遍。要不要上收成"全图唯一中断点"见 D10（暂不做）。
WRITE_TOOLS: set[str] = set()


def dispatch(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["chat_model", "plan_model"]]:
    ctx = runtime.context
    if ctx is None or ctx.toolbox is None:      # §4.3 第 4 条：缺了直接炸，不许静默降级
        raise RuntimeError("AgentContext.toolbox 未注入：调用方漏传 context")
    reset = {"tool_rounds": 0, "cited_chunks": [], "revision_round": 0}
    return Command(update=reset, goto="plan_model" if state.get("mode") == "plan" else "chat_model")


async def chat_model(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["tools", "__end__"]]:
    ctx = runtime.context
    if ctx.tool_mode:
        # 形状不变，只换工具集（2026-11-26）：chat 只挂只读，plan 才挂全量。
        # 为什么 chat 不能挂写工具：写/删里有 interrupt，而聊天接口还没有 resume 入口，
        # 用户不理确认继续发消息 → 挂起的 tool_calls 变成孤立消息 → 下一次模型调用 400（PITFALLS #34）。
        tools = ALL_TOOLS if state.get("mode") == "plan" else READ_TOOLS
        model = get_chat_model().bind_tools(tools)
    else:
        model = get_chat_model()                     # 旧路径（预取模式）不挂工具
    ai = await model.ainvoke([SystemMessage(_chat_system(state, ctx)), *state["messages"]])
    return Command(update={"messages": [ai]}, goto="tools" if ai.tool_calls else END)


async def approval(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["tools", "chat_model", "plan_model"]]:
    ai = state["messages"][-1]
    pending = [c for c in (ai.tool_calls or []) if c["name"] in WRITE_TOOLS]
    if not pending:                              # 只读工具：直接放行
        return Command(goto="tools")

    decision = interrupt(
        {
            "action": pending[0]["name"],
            "question": _question_for(pending[0]),
            "draft": pending[0]["args"],          # ← pending_approval.draft 就是它，不另造
            "revision_round": state.get("revision_round", 0),
        },
        response_schema=ApprovalDecision,         # pydantic：type = approve / edit / reject
    )
    if decision.type == "approve":
        return Command(goto="tools")
    if decision.type == "edit":                   # 同官方 HITL：只改参数，不许换工具
        return Command(update={"messages": [_with_edited_args(ai, decision.args)]}, goto="tools")

    # reject：必须给**每一个**待执行的 tool_call 补一条 ToolMessage，否则下一轮模型调用会因
    # "tool_calls 没有对应结果" 直接 400（官方 HumanInTheLoopMiddleware._answer_message 就这么做）
    notes = [
        ToolMessage(content=f"用户拒绝了这次操作，理由：{decision.message}", tool_call_id=c["id"], status="error")
        for c in ai.tool_calls
    ]
    back = "plan_model" if state.get("mode") == "plan" else "chat_model"
    return Command(
        update={"messages": notes, "revision_round": state.get("revision_round", 0) + 1},
        goto=back,
    )


def after_tools(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["chat_model", "plan_model", "fallback"]]:
    rounds = state.get("tool_rounds", 0) + 1
    cited = _merge_cited(state.get("cited_chunks") or [], _current_turn(state["messages"]))  # 只认 search_notes
    update = {"tool_rounds": rounds, "cited_chunks": cited}
    back = "plan_model" if state.get("mode") == "plan" else "chat_model"

    if state["remaining_steps"] <= 2:              # 安全闸：再走就要撞 recursion_limit 抛异常
        return Command(update=update, goto="fallback")
    if rounds >= MAX_TOOL_ROUNDS:                  # 产品闸：4 轮（D4）
        return Command(update=update, goto="fallback")
    if len(cited) > len(state.get("cited_chunks") or []):
        runtime.stream_writer({"type": "sources", "items": cited})   # 让 sources 仍先于正文到达
    return Command(update=update, goto=back)


def fallback(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["__end__"]]:
    return Command(update={"messages": [AIMessage(content=FALLBACK_TEXT)]}, goto=END)
```

装配（`agent/graph.py`）：

```python
def build_graph(checkpoint):
    builder = StateGraph(ChatState, context_schema=AgentContext)   # ⚠️ 漏了它 context 被静默丢弃（§5.8）
    for name, fn in [
        ("dispatch", dispatch), ("chat_model", chat_model), ("plan_model", plan_model),
        ("approval", approval), ("tools", ToolNode(ALL_TOOLS)),
        ("after_tools", after_tools), ("fallback", fallback),
    ]:
        builder.add_node(name, fn)
    builder.add_edge(START, "dispatch")
    builder.add_edge("tools", "after_tools")
    return builder.compile(checkpointer=checkpoint)
```

> `chat_model` / `plan_model` 共用一个内部 helper（`_model_step(state, system)`），**只有 system prompt 不同**。
> 不要为了省这点代码在**一个节点里 `if mode`**——那样 `plan_model` 这个名字就名不副实，图的形状也读不出来了。

### 5.4 返回注解必须写 `Command[Literal[...]]`（编译期就能抓错）

`add_node` 会从函数返回注解里抽出 `ends`（`langgraph/graph/state.py:836-861`），`compile()` → `validate()` 再逐个核对
目标节点是否存在（`state.py:1163-1168`）。实测：

```python
def bad(state) -> Command[Literal["chat_modell", "plan_model"]]:   # 少了个 l
    return Command(goto="chat_modell")

StateGraph(ChatState).add_node("dispatch", bad)      # compile() 直接
# ValueError: Found edge ending at unknown node `chat_modell`
```

所以**每个返回 `Command` 的节点都要写注解**，它等价于一条免费的路由断言；不写也不会运行出错，但改名字时会安静地漏到线上。
`add_node(..., destinations=[...])` 只影响渲染，**不能拿它代替注解**（源码注释写明 "only used for graph rendering"）。

### 5.5 预算：两道闸 + 一条算术

| 闸 | 位置 | 判据 | 触发后 |
|---|---|---|---|
| 产品闸 | `after_tools` | `tool_rounds >= 4`（D4） | `fallback` 节点出交代话术 |
| 安全闸 | `after_tools` | `remaining_steps <= 2` | 同上，`df_trace` 记 `tool_budget_exhausted` |

**为什么要两道**：自数的 `tool_rounds` 和 LangGraph 的 `recursion_limit` 是两套预算，对不上时会出现
"我以为还有轮次，实际已经撞到递归上限直接抛异常"。`remaining_steps` 是框架托管值（`managed/is_last_step.py`：
`stop - step`），**只用于安全判断**；`tool_rounds` 只用于产品预算和评测统计。

**步数算术**（1 轮工具循环 = 模型 + approval + tools + after_tools = **4 步**）：

```
dispatch(1) + 4 轮 × 4 步(16) + fallback(1) = 18
```

`recursion_limit` **显式设 22**，别依赖默认 25：以后往图里加节点，默认值就不再安全，而且报错是
`GraphRecursionError`——用户看到的是"服务错误"，不是"这轮查多了"。超出 → `fallback`，**不是"剥掉工具硬答"**。

### 5.6 中断与恢复：确认在工具层，`approval` 暂空放行

> **2026-11-25 用户改口径（v0.5.1）**：确认**先落在工具层**——`save_plan` / `delete_plan` 各自 `interrupt`，
> 只读工具一律不打扰。理由是这一步不依赖图、现在就能跑通并测住；`approval` 节点因此**暂时空放行**（`WRITE_TOOLS = set()`），
> **不要两边都拦**，否则用户会被问两遍。把中断上收成"全图唯一中断点"是 **D10**，已定为"暂不做"。

> ⚠️ **中断没被回应就继续聊，会留下孤立 `tool_calls`（2026-11-26 实测）**：线程处于中断态时再发一条新消息，
> LangGraph 会**丢掉挂起的 task、从入口重新跑** —— 历史里剩下一句"有 `tool_calls`、没有对应 `ToolMessage`"的
> `AIMessage`，下一次真实模型调用直接 400（OpenAI 兼容协议要求每个 tool_call 后必须跟 tool 消息）。
> 所以 **chat 模式不挂写工具**（`READ_TOOLS`），写/删只在 plan 模式可用；等 P3 做出 resume 入口再放开。

**官方语义（留给以后上收时用）**：langchain 1.5.2 的 `HumanInTheLoopMiddleware` 是在 `after_model` 里
`decisions = interrupt(hitl_request)["decisions"]`（`agents/middleware/human_in_the_loop.py:821`），
即**工具执行之前**拦，而不是在工具内部拦。真上收时按这张表映射 `API.md` §2.3：

| `API.md` §2.3 action | 图里做什么 | 对应官方语义 |
|---|---|---|
| `approve` | `Command(goto="tools")`，工具真执行 | `approve` |
| `edit` | 改写这条 `tool_call.args` 后 `goto="tools"`（不许换工具） | `edit` 的 `edited_action` |
| `reject` | 给每个 `tool_call` 补 `ToolMessage(status="error")`，`revision_round+1`，回模型 | `reject` → `_answer_message` |

**⚠️ 工具内中断的真实代价（实测 spike A12）**：同一个 `tool_calls` 批次里有多个工具时，若其中一个工具内部
`interrupt`，**恢复后整批工具会从头重跑**——实测计数器 1 次 → 恢复后 2 次。
所以**写工具必须幂等**，这不是风格问题：
- `save_plan`：同周覆盖（supersede + create），重跑只会多一行 `superseded` 历史，**不会出现两份生效计划**（部分唯一索引兜底）；
- `delete_plan`：删除幂等（第二次返回 `PLAN_NOT_FOUND`，不是二次删除）；
- 同批里的只读工具重跑只是多一次查询，无害。

**恢复三件事**（都是踩过的坑，见 `PITFALLS.md` #19/#20）：
1. `ainvoke(Command(resume=...), config, context=ctx)` —— **必须重新传 `context`**，否则 `runtime.context` 是 `None`；
2. **不要传 `state`**（见 §5.2）；
3. `graph.py` 把 `__interrupt__` 翻成 `pending_approval` 时补 `thread_id`（`= str(conversation_id)`）——
   `Runtime` 拿不到 `config`，会话 id 只有调用方知道。

### 5.7 流式与事件：`sources` 靠 custom 事件，不靠"等流结束"

`chat_stream` 改成双模式消费：

```python
# 工具箱只持 session 工厂：每个工具调用自己开、自己还（2026-11-26 改）
ctx = AgentContext(user_id=user_id,
                   toolbox=ToolBox(SessionLocal, user_id, make_tool_trace_writer(user_id)),
                   tool_mode=settings.rag_prepass == 0)
state = {"messages": [HumanMessage(content=content)], "mode": "chat",
         "retrieved": chunks, "tool_rounds": 0, "cited_chunks": [], "revision_round": 0}
    config = {"configurable": {"thread_id": str(conversation_id)}, "recursion_limit": 22}

    async for mode, payload in runtime.graph.astream(state, config, context=ctx,
                                                     stream_mode=["messages", "custom"]):
        if mode == "messages":
            chunk, _meta = payload
            if isinstance(chunk, AIMessageChunk) and chunk.content:
                yield "delta", chunk.content
        elif mode == "custom" and payload.get("type") == "sources":
            yield "sources", payload["items"]          # ← 先于正文到达，前端契约不变

    snap = await runtime.graph.aget_state(config)      # 兜底：custom 没接上/降级时补一次
    if not pushed_sources and snap.values.get("cited_chunks"):
        yield "sources", snap.values["cited_chunks"]
```

- **为什么不只在流结束后 `aget_state`**：那样 `sources` 会排在正文之后，前端得改成"回答完再补引用"，
  等于白改一次前端契约。实测节点里 `runtime.stream_writer(...)` → `stream_mode="custom"` 可用（spike A13/A14）。
- **`messages` 模式返回的是 `(chunk, metadata)` 元组**，两种模式混用时每条都是 `(mode, payload)`，别按单模式解包。
- 旧路径（`RAG_PREPASS=1`）不变：`chat_stream` 先检索、先推 `sources`，图里不挂工具，`approval` 走空放行。
- **本期仍不写 `df_message(kind='tool')`**（D3），工具流水只在 `df_trace` 里。

### 5.8 装配与入口：三处必须对上

| 位置 | 必须做什么 | 漏了会怎样 |
|---|---|---|
| `graph.py::build_graph` | `StateGraph(ChatState, context_schema=AgentContext)` | **实测：不报错，`context` 被静默丢弃**（spike A10），工具里 `runtime.context` 才是 `None` |
| `context.py::AgentContext` | 新增 `tool_mode: bool` 字段 | 见下：别再读模块级 env |
| `chat_stream` / `plan_service` | 每请求构造 `context`、`config` 里带 `recursion_limit` | 前者工具全挂，后者步数不受控 |

**`tool_mode` 为什么进 `context`、不再用模块级 `TOOL_MODE`**：现在 `nodes.py` 里是
`TOOL_MODE = os.getenv("RAG_PREPASS", "1") == "0"` —— **import 时取值**，于是
① `.env` 改完要重启才生效；② 同一进程里没法同时跑 A/B 两组；③ 万一 `load_dotenv` 比 `nodes` 后执行，
读到的就是错的（PITFALLS #6 同一类问题）。放进 `AgentContext` 后：一个编译好的图，每请求决定挂不挂工具。

### 5.9 施工顺序（P1~P5，每步都有可执行验收）

| 步 | 做什么 | 验收（不再是"看着对"） |
|---|---|---|
| **P1 装线** | ① `state.py` 加 `mode`/`tool_rounds`/`cited_chunks`/`revision_round`/`remaining_steps`；② `graph.py` 按 §5.3 装配（7 节点 + 2 静态边）；③ `nodes.py` 写 `dispatch`/`chat_model`/`plan_model`/`approval`(先空放行)/`after_tools`/`fallback`；④ `conversation_service.chat_stream` 传 `context`、开 `recursion_limit`、session 包住 `astream` | ① `pytest` 绿、`ruff check` 过；② 真库问一句需要检索的问题：**SSE 出现 `delta` 且内容里有笔记来源**，`df_trace` 有 `kind='tool'` 行；③ 问"你好"：**不产生任何工具调用**（对比旧路径每轮必查 330ms）；④ `build_graph(...).get_graph().draw_mermaid()` 里只有 2 条实线 |
| **P2 `sources`** | `after_tools` 收 `cited_chunks` + custom 事件 + 兜底；`fetch_chunk_context` 的返回补 `source_name` / `score=0.0` / `backfilled=True` | 前端 `sources` 在首个 `delta` 之前到达；展开块显示"同节补充"（不是 `0.00`）；同一块搜两次只出现一次 |
| **P3 计划模式** | 打开 `approval` 的真中断；`/plans/generate` 传 `mode="plan"` 并把 `__interrupt__` 翻成 `pending_approval`；`/plans/confirm` 三分支 | `approve` → 表里多一行 `approved`；`edit` → 用改后的 `days` 落库且**不再调模型**；`reject` → `revision_round` +1、模型重排、**没有**任何写库；`resume` 带 `context` 才成功（不带必炸，回归项） |
| **P4 单测（7 条）** | `FakeToolBox`，不连库不调模型 | ① 缺 `context` 直接 `raise`；② 有/无 `tool_calls` 两种路由；③ 4 轮后走 `fallback`；④ `cited_chunks` 去重 + 每轮复位；⑤ `reject` 给每个 `tool_call` 都补了 `ToolMessage`；⑥ `edit` 只改参数不放行换工具；⑦ `remaining_steps` 很低时不抛 `GraphRecursionError` |
| **P5 评测** | `eval/agent/cases/*.jsonl` + 口径重开 | 报数带 n / 轮数上限 / 口径日期 / 分层；**不许和旧的 95.0% 混比** |

> **spike 在哪**：§5.1~§5.8 的每条断言都跑过一遍（**16/16**），脚本已落成
> `scripts/precheck/check_graph_shape.py`（和 `check_loader.py` 同级，不连库、不调模型）。
> **升级 langgraph 之前先跑它**——它验的是框架语义，红了先怀疑版本，别怀疑自己的图。

### 5.10 参考项目（源码级，2026-11-25 复核）

| 项目 | 文件 | 拿到的做法 | 我们的取舍 |
|---|---|---|---|
| `JoshuaC215/agent-service-toolkit` | `src/agents/command_agent.py` | 纯 `Command` 演示：**没有一条 `conditional_edges`**，节点注解 `Command[Literal["node_b","node_c"]]`，`Command(update=..., goto=...)` 同时改状态和路由 | 直接照抄形状；这也是"`Command` 够用、不必再上条件边"的证据 |
| 同上 | `src/agents/knowledge_base_agent.py` | `kb_agent` = `retrieve_documents → prepare_augmented_prompt → model`，固定前置检索 | 我们**保留成 `RAG_PREPASS=1` 的对照组**，不删 |
| 同上 | `src/agents/rag_assistant.py` | `remaining_steps < 2 and tool_calls` → 模型节点直接返回固定话术；prompt 里明写 `NOTE: THE USER CAN'T SEE THE TOOL RESPONSE` | 安全闸照抄；**那句提示词必须进 `AGENT_PROMPT`**（模型不会自动知道"用户没看到工具结果"） |
| 同上 | `src/agents/interrupt_agent.py` | 节点内 `interrupt()`，恢复后**重新进入该节点**（所以节点里别放有副作用的活儿） | `approval` 节点只做 `interrupt`，不写库 |
| `GiovanniPasq/agentic-rag-for-dummies` | `project/rag_agent/graph.py` | `ToolNode` + `add_edge("tools","should_compress_context")` + `fallback_response` 节点 + `compile(interrupt_before=[...])` | `tools → after_tools` 这条静态边就是学它的 |
| 同上 | `project/rag_agent/edges.py` | 预算判断在**边函数**里：`iteration >= MAX or tool_count > MAX` → `fallback_response` | 我们把这套判断收进 `after_tools` 节点（因为要用 `Command` 路由，不需要额外边函数） |
| 同上 | `project/rag_agent/graph_state.py` | `Annotated[int, operator.add]` 累加计数器；`accumulate_or_reset` 做"整轮重置" | `tool_rounds` 用普通 int + `dispatch` 清零；`cited_chunks` 用 list + 去重合并（不用 `operator.add`，避免跨轮累积） |
| `langchain` v1.5.2（本机） | `agents/middleware/human_in_the_loop.py` | 在 `after_model` 里 interrupt，`approve/edit/reject/respond` 四态；`edit` 钉死工具名、参数过 schema；`reject` 回灌 `ToolMessage` | 取三态（`respond` 暂无场景，不做）；`approval` 的位置、`edit`/`reject` 的写法全部对齐它 |

### 5.11 与旧版 §5 的差异（逐条裁决）

| 旧版 | 新版 | 为什么 |
|---|---|---|
| `START` 按 `mode` 条件分叉 | `START → dispatch`，由 `dispatch` 用 `Command` 路由 | 形状固定；`mode` 是数据，不该参与建图 |
| `[clarify?]` 入口节点 | **不做**独立 clarify 节点 | 澄清放进 `approval` 的 `question`（"我假设你周末有空，对吗"），少一个节点、少一次 LLM 调用（D7 据此收口） |
| `plan_context` 固定读打卡 | `plan_model` 里由模型调 `get_study_stats` | 读统计本来就是工具；固定前置等于又造一条 `kb_agent` 单向路 |
| `draft` 节点 + `draft` 状态字段 | **删掉**，草案 = `save_plan` 的 `args`，`approval` 直接取 | 两处存同一份数据必漂移；`API.md` §2.4 也要求草案不落表 |
| `await_approval` 只在 plan 模式 | `approval` **每轮都过**，无写操作时空放行 | 形状固定；省得"chat 里调 `save_plan`"成为绕过确认的后门 |
| 超预算"剥掉工具硬答" | `fallback` 节点出交代话术 | 模型硬答 = 编答案；谁来说这句话必须明确（D4 之外的第 2 条） |
| 中断只在 `await_approval` | **改/删都在工具层 `interrupt`**（`save_plan` + `delete_plan`），`approval` 暂空放行 | 用户 2026-11-25 定：确认不依赖图，先让策略在工具层成立并测住；上收成唯一中断点见 D10（暂不做） |
| 状态里 `tool_round` / `plan_status` | `tool_rounds`（复数，评测用）/ `revision_round`；**不设** `plan_status` | `plan_status` 没有消费方，只会和 `df_study_plan.status` 两处打架 |

---

## 6. 工具调用的留痕与降级

### 6.1 每次工具调用写一条 `df_trace(kind='tool')`

```json
{
  "tool": "search_notes",
  "args": {"query": "子图怎么合并状态", "top_k": 6},
  "status": "ok",
  "latency_ms": 412,
  "result_chars": 1832,
  "result_preview": "12.子图.md > 子图与父图 ……",
  "truncated": false,
  "error": null,
  "tool_round": 1
}
```

**为什么不存完整返回**：`content` 里是笔记正文，1428 条 chunk 的真实文本会让 `df_trace` 变成第二个语料库；第 4 步算指标只需要 `tool` + `args` + `status` + 命中 id。要复现细节，用 `chunk_id` 回查。

### 6.2 降级规则（工具层对齐检索层三态）

| 情况 | 工具返回 | 图的行为 | trace |
|---|---|---|---|
| 正常 | `status: ok` | 继续 | `ok` |
| 查到了但没内容 | `status: empty` | 让模型老实说没有 | `empty` |
| 服务异常 | `status: degraded` | 允许重试一次（同参数）；再失败就让模型告知用户 | `degraded` |
| 参数/权限错 | `status: denied` | 不重试，模型改参数或放弃 | `denied` |

**工具异常绝不冒泡进图**：冒泡会把整轮 500 掉，用户看到的是"服务错误"而不是"这次查不到"。所有工具内部 `try/except`，按上表包装。

### 6.3 前端要不要看到工具流水

**本期不写 `df_message(kind='tool')`**。理由：`API.md` §5.5 的 `kind` 字段是给"可读文本投影"用的，工具调用是执行细节；前端计划页只需要 `stage` 事件的进度文案（`reading` / `analyzing` / `drafting` / `saving` / `revising`），这五个已经在 `API.md` §2.1 定好。等真的要做"AI 查了哪几篇笔记"的展示，再写投影。

---

## 7. 落库：`df_study_plan`

### 7.1 表结构

**照抄 `API.md` §5.2，不新增列**：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | |
| `week_start` | date | 部分唯一索引 `(user_id, week_start) where status='approved'` |
| `days` | jsonb | 计划正文（同 `draft.days`） |
| `note` | text | 汇总说明 |
| `status` | varchar(20) | `draft` / `approved` / `superseded` |
| `thread_id` | varchar(80) | 对应 LangGraph 会话 |
| `created_at` | timestamptz | 默认 `now()` |

新迁移 `down_revision = 09ad02c8802a`（当前 HEAD）。

### 7.2 状态机

```
（生成阶段）草案只活在 checkpoint 的 state 里，不落表
        │
   approve│
        ↓
   approved ──（同周再 approve）──→ superseded
```

**本期只落 `approved` / `superseded`**：

- `draft` 不落库的理由：生成阶段用户可能连着改 3 轮，每轮写一行 `draft` 就是脏数据；草案的真相在 checkpoint（ADR-007 双轨制）。
- 表结构保留 `draft` 枚举值，留给以后"草稿箱"功能，**不是现在要用的**。

### 7.3 approve 事务

同一事务内：旧 `approved → superseded`，新记录 `approved` 落库。靠部分唯一索引兜底"一个用户一周只能有一份生效计划"。

**幂等**：用户重复点 confirm / 网络重试 → 不报 500，照常执行（旧的 superseded，新的 approved）。真正冲突（比如同一 `thread_id` 两次 approve）返回 `PLAN_CONFLICT`。

---

## 8. 评测口径（第 4 步用，但第 1 步就要把字段留好）

### 8.1 指标定义

| 指标 | 定义 | 分母 | 备注 |
|---|---|---|---|
| **首调准确率** | 第一次调用的工具 = 期望工具 | 有期望的题 | 最严格，面试最敢讲 |
| **集合准确率** | 实调工具的集合 = 期望集合（顺序无关） | 有期望的题 | 允许多调一个辅助工具 |
| **参数准确率** | 关键参数一致（`days` 精确、`top_k` 忽略区间内） | 首调正确的题 | 只判"关键参数"，不判全部 |
| **任务完成率** | 最终 `draft` 覆盖期望的科目/总时长区间/天数 | 全部计划题 | 口径必须写清是"覆盖"还是"全等" |

> ⚠️ **报数必须带**：n、工具轮数上限、口径日期、分层（`chat` / `plan`）。
> ⚠️ **小样本只报方向不报百分点**：8 条估 +3.3pp、全量只有 +1.6pp（`DECISIONS.md` 11-25）——**30 条以下不给百分比**。

### 8.2 数据集

`eval/agent/cases/agent-cases-v1.jsonl`，一行一题：

```json
{"id": "agent-001", "mode": "plan",
 "query": "帮我排一下这周的计划，周三晚上没空",
 "expected_tools": ["get_study_stats", "list_spaces"],
 "expected_first_tool": "get_study_stats",
 "expected_args": {"get_study_stats": {"days": 28}},
 "must_cover": {"subjects": ["LangGraph"], "total_minutes": [300, 600]}}
```

数据来源：`df_trace(kind='tool')` 回读实测调用，**不解析服务端日志**（日志格式会变，表结构有迁移约束，稳定得多）。

---

## 9. 测试策略（第 1 步的交付物）

| 测什么 | 怎么测 | 为什么 |
|---|---|---|
| schema 严格性 | 多传一个字段 → 被拒 | 模型爱加 `user_id` / `reason` 之类的野生字段 |
| 身份不可注入 | 工具 schema 里搜不到 `user_id` | 这是安全红线，回归时最容易被"顺手加个参数"破坏 |
| 三态区分 | 检索抛异常 → `degraded`；返回空 → `empty` | 混淆过一次（PITFALLS #17），必须钉死 |
| 上限截断 | `top_k=50` → 实际 8；单条 content 超 800 字 → 截断并标 `truncated` | 预算失控是 tool loop 死循环的次要原因 |
| 计划幂等 | 同周 approve 两次 → 只有一条 `approved`，旧的是 `superseded` | 用户重试不该产生两份计划 |
| 参数校验 | `minutes` 12 小时/天 → `TOOL_ARGS_INVALID` | 防"一天学 12 小时"的荒唐计划 |

**测试原则**：`tests/unit/test_agent_tools.py` 用 `FakeToolBox`，**不连数据库、不调模型**——ARCH §8 只要求 `unit` 层；也避免每跑一次测试就烧 `qwen3.7-plus` 的余额（它走账户余额，见 `STATUS.md` 注意事项 1）。

---

## 10. 待确认的决策（写实现前逐条定）

| # | 问题 | 我的建议 | 影响 |
|---|---|---|---|
| D1 | `create_study_plan` 第 1 步就落库，还是先只写 schema？ | **落库**：表结构 `API.md` §5.2 已定死，不算新增设计；不落库这个工具只能测参数校验，且第 3 步必然返工 | 第 1 步 +半天（模型 + 迁移 + 最小 service） |
| D2 | `thread_id` 口径冲突：`API.md` §2.2 示例是 `"plan-u1-20261109-a3f2"`，ADR-007 / `ARCH.md` §4.3 说 `thread_id = str(conversation_id)` | ✅ **已定（2026-11-25）**：`API.md` 升 v3.20，示例改为会话 id，并新增**必填** `conversation_id`（`df_conversation.space_id` 外键决定不能服务端隐式建会话） | 第 3 步 `plan_service.generate(user_id, conversation_id, week_start)` 三个参数，别漏 `conversation_id` |
| D3 | 工具结果写不写 `df_message(kind='tool')` | **本期不写**，只写 `df_trace` | 少一张投影的维护；要做"查了哪几篇"展示时再加 |
| D4 | tool loop 上限 | **4 轮** | 大于 4 轮基本是模型在打转，收益趋零、成本线性涨 |
| D5 | 生成阶段的 `draft` 落不落 `df_study_plan` | **不落**，只活在 checkpoint | 避免每轮修订都写脏数据 |
| **D6** | 要不要加**第二个检索工具** `fetch_chunk_context(chunk_id)`，把"按节回填"从固定机制改成模型按需展开？ | ✅ **已定（2026-11-25，听建议采纳）**：加，见 §3.4。回填改按需，`RAG_SECTION_EXPAND` 在这条路径默认关 | 工具 4→5；⚠️ 召回指标不受影响（回填块不参与 Recall/MRR），但**连贯性 58.7% 和生成质量要重测** |
| **D7** | 计划模式要不要"澄清前置"节点（用户说"周三没空"但没说哪天有空时）？ | ✅ **已定（2026-11-25，见 §5.11）**：**不做独立节点**。澄清放进 `approval` 的 `question`（"我假设你周末有空，对吗？"），用户拒绝/编辑即等于回答；`draft.assumptions[]` 暂不加（多一个字段就多一处契约变更，等真有"假设"要展示再加） | 少一个节点、少一次 LLM 调用；`API.md` §2.2 不动 |
| **D8** | 上下文压缩（`compress_context` 节点 / 工具输出 offload）现在做吗？ | **现在不做，留位置**：先靠"单条 800 字 + 6KB 总预算 + 4 轮上限"顶住；触发条件是实测某轮上下文 > 模型窗口的 60% | 多一个节点 + 一次额外 LLM 调用（成本） |
| **D9** | `confirm` 的 `approve` / `revise` 要不要对齐官方 HITL 的 `approve` / `edit` / `reject` / `respond`？ | ✅ **已定（2026-11-25，听建议采纳）**：`API.md` 升 **v3.21**，`action` 改为 `approve` / `edit` / `reject`；`edit` 直接带改后的 `days` 落库，`reject` 带理由回灌模型重排 | 前端计划页按钮从 2 个变 3 个（确认 / 直接改 / 不要这版） |
| **D10** | 改/删的确认要不要从工具层上收进 `approval`，让"所有写操作只有一个中断点"？ | ✅ **已定（2026-11-25 用户定，v0.5.1）**：**暂不挪**。确认统一放工具层（`save_plan` / `delete_plan` 各自 `interrupt`），`approval` 空放行——**两边都拦会让用户被问两遍** | 工具层已经测住（`tests/unit/test_agent_tools.py` 6 条）；上收的收益（中断点唯一）等工具层跑过真实对话再看 |

---

## 11. 与 ADR-011 的关系：检索必须从「前置流程」改成「工具」

> 这一节回答一个必须回答的问题：**现在的 RAG 是固定流程，Agent 要的是模型自己决定查不查、查几次。怎么改？**

### 11.1 现状：现在的检索是 pipeline，不是 agent

`services/conversation_service.py::chat_stream` 的顺序是写死的：

```
用户提问 → 无条件下 search_reranked() → 把 chunks 塞进 state["retrieved"] → 进图 → 节点只拼 prompt
```

模型**没有任何机会**决定"这句话要不要查笔记"。ADR-011 当时这么定是对的（理由见下），但它同时也把"检索决策权"从模型手里拿走了。代价 ADR-011 自己就记着：

| 代价 | 实测 |
|---|---|
| 每轮都检索（连"你好"也查一次） | 330~365ms，其中约 300ms 是 embedding 往返，PG 查向量只要几毫秒 |
| 一次没搜到就无法补救 | 模型不能"换个说法再查一次"，只能拿着错的上下文作答 |

### 11.2 为什么当时不能进图

ADR-011 的原话：检索节点要查 pgvector 就必须有 session；**节点里一旦建 session，`agent/` 就没法脱离 FastAPI 单跑了**（ARCH §3 铁律）。

这条约束现在**已经解掉了**：`ToolBox` 通过 `context` 注入（§4），工具拿到的是别人传进来的对象，`agent/` 依旧不 import `sqlalchemy`、不建 session。**ADR-011 的前提消失了，它的结论就该重审**——不是它写错了，是约束变了。

### 11.3 正确形态：agentic RAG

| 维度 | pipeline（现在） | agentic（目标） |
|---|---|---|
| 谁决定检索 | 代码 | 模型 |
| 几次 | 固定 1 次 | 0~N 次（受 4 轮上限约束） |
| 换词重试 | 不支持（改写实验已否掉，见 `DECISIONS.md` 11-25） | 模型看到 `empty` 自己换说法再查 |
| "你好"这类 | 也检索 | 不检索，省 300ms |
| 评测口径 | 离线 chunkR@6 | 工具级 + 端到端（§8） |

**注意 §11.4 的第一条：`space_id` 那种"看起来能加，实际上实现不了"的参数，就是这次重审顺手挖出来的。**

### 11.4 迁移路径（三步，不许一次性切）

| 步 | 做什么 | 为什么这样切 |
|---|---|---|
| 1 | 工具写好、单测绿，**但先不接进 chat 链** | 工具本身可独立验证，不碰线上路径，风险最低 |
| 2 | chat 链改 tool loop，保留 `RAG_PREPASS=1`（默认仍走旧路径） | 两条路都活着，才能 A/B；旧路径是对照组 |
| 3 | A/B 有数据后再把默认值切成 `RAG_PREPASS=0` | 没有数据就切 = 拍脑袋，RAG 阶段已经吃过"8 条估 +3.3pp"的亏 |

> **⚠️ 实际执行：2026-11-26 已切（`.env` 加 `RAG_PREPASS=0`），但第 3 步的前置条件没满足 —— 没有 A/B 数据。**
> 这是**按产品判断切的**（模型自主检索是这一阶段的目的，不是拿指标换来的），所以：
> ① 旧路径的 95.0% 只能当**对照组基线**，不能当新路径的成绩；② 真请求实测过一次（模型自调 `search_notes` 649ms、`sources` 6 条先于正文），
> 但**没有跑评测集**，所以新路径的召回/生成质量目前**没有数字**；③ 随时可 `RAG_PREPASS=1` 切回。
>
> **⚠️ 副作用（已知）**：`/admin/metrics` 只聚合 `kind='rag'`。切到 agent 后检索走工具、写的是 `kind='tool'`，
> 所以运维看板里的"检索请求数/延迟/三态"会在 24h 窗口里逐渐归零，health 会说"没有检索请求"。
> 这不是故障，是看板还没加 tool 维度（P5 评测前补）。

**RAG 阶段的资产全部保住，不重写**：精排（`qwen3.7-text-rerank`）、按节回填（window=2）、`min_score=0.5`、三态降级、`df_trace` —— 它们只是从 `chat_stream` 搬进 `ToolBox.search_notes`。**搬错一个，95% 的 chunkR@6 就白干了。**

### 11.5 ⚠️ 指标口径必须重开，不许新旧混比

旧的 `chunkR@6 95.0% / AllHit@6 86.7% / MRR 0.6553`（73 条标注 / 60 正，k=6，11-25 精排口径）是**"固定检索一次"**的离线口径。
agentic RAG 下，一次问答可能是 1 次或 3 次检索的**并集**，召回率会自己变高——**这不是模型变强了，是口径变宽了**。

所以切过去之后：
1. 旧数字继续作为 `RAG_PREPASS=1` 的基线，**保留可对比**；
2. 新路径单独开口径（`eval/agent/`），报数必须写"agentic 口径、最多 N 次检索"；
3. **不许**拿新路径的数字和 95.0% 直接比。

### 11.6 待确认：ADR-012 草案

按项目规矩（`DECISIONS.md` 只增不改），ADR-011 不改写，**新增 ADR-012** 声明取代关系。草案：

> **ADR-012 检索从图外前置改为图内工具（agentic RAG）**
> - **背景**：ADR-011 把检索放在 `chat_stream` 前置，理由是"节点建 session 会破坏 agent 分层"。该约束已由 `ToolBox` + LangGraph `context` 注入解除。
> - **决策**：`search_notes` 成为工具，由模型决定调用次数与检索式；`RAG_PREPASS` 开关保留旧路径做 A/B，默认值在拿到对比数据后再切。
> - **代价**：延迟方差变大（0~N 次 embedding）；评测口径必须重开（§11.5）；`chat_stream` 的降级逻辑要搬进 `ToolBox`。
> - **状态**：⬜ 待确认（等 D1~D5 一起定）

---

## 12. 参考项目对照（2026-11-25 调研）

> 目的不是"抄"，是**校准**：我们的方案里有几条是拍脑袋定的，拿真实在跑的项目对一遍，才知道哪些是行业共识、哪些是我们自己的取舍。

| 项目 | 星数 | 为什么看它 |
|---|---|---|
| `JoshuaC215/agent-service-toolkit` | 4.6k | ADR-007 引过；FastAPI + LangGraph + `interrupt` + supervisor 全套 |
| `GiovanniPasq/agentic-rag-for-dummies` | 4.4k | 模块化 agentic RAG（`nodes` / `edges` / `tools` 分层），形态最接近我们要做的 |
| `langchain-ai/open_deep_research` | 12.7k（已归档） | 澄清 → 简报 → 监督者 → 子研究者 → 压缩，完整范式 |
| `langchain-ai/deepagents` | 31.6k | 官方"带规划 / 子代理 / 上下文中介"的 harness |
| `langchain` v1 `HumanInTheLoopMiddleware` | — | HITL 的官方语义：`approve` / `edit` / `reject` / `respond` |

### 12.1 值得直接抄的六条

| # | 模式 | 出处 | 我们原来 | 改成 |
|---|---|---|---|---|
| 1 | **两级检索**：先 `search_child_chunks`（带 `parent_id`）→ 模型判断片段是否够 → 不够再 `retrieve_parent_chunks(parent_id)` | dummies `tools.py` | 固定按节回填 window=2，**无条件** +39% 字符 | 加第二个工具按需展开（**D6 待确认**），把"回填"从机制变成模型的选择 |
| 2 | **超预算走 fallback 节点**，由节点生成交代话术 | dummies `edges.py`；ast `RemainingSteps` | "剥掉工具硬答"，没说谁来说这句话 | §5.5 已改：`RemainingSteps` + `fallback` 节点 |
| 3 | **澄清前置**：`clarify_with_user` 作为入口节点，结构化输出 `need_clarification`，`Command(goto=...)` | ODR `deep_researcher.py` | 只有"计划确认"一次 interrupt | ⬜ **不照抄**：形状固定优先，澄清下沉到 `approval` 的 `question`（§5.11）；`assumptions[]` 进 `draft` 结构可另开（D7） |
| 4 | **上下文压缩**：按 token 计数触发 `compress_context`；deepagents 直接"把工具输出 offload 到磁盘" | dummies `nodes.py`；deepagents README | 只有"单条 800 字"这一道闸 | 先靠工具输出预算顶住；压缩节点列为下一轮（**D8**） |
| 5 | **HITL 四态** `approve` / `edit` / `reject` / `respond`；`reject` 会把"用户拒绝 + 理由"作为 ToolMessage 回灌给模型，`edit` 不许换工具、参数必须过该工具 schema | `HumanInTheLoopMiddleware` | 只有 `approve` / `revise` + 自由文本 | 映射成官方语义（**D9**），`interrupt(value, response_schema=...)` 做校验 |
| 6 | **prompt 里明说"用户看不到工具返回"** | ast `rag_assistant.py` 的 instructions | 没写 | 加进 `agent/prompts.py`，否则模型会把工具结果当成"已经告诉用户了" |

### 12.2 反面证据：不要把"agent 化"当成普遍真理

`agent-service-toolkit` 里同一个仓库有**两种检索形态**：

- `kb_agent`：`START → retrieve_documents → prepare_augmented_prompt → model → END`，**固定前置检索，没有工具**
- `rag_assistant`：`database_search` 当工具，ReAct 循环

这告诉我们：**pipeline vs agentic 不是对错，是产品问题**——知识库问答每次都必须查，助手才该自己决定查不查。

⭐ 据此修正我们的口径：**chat 走 agentic（§11）；计划生成那条链更像 `kb_agent`**——它**天然需要先读打卡数据**，把"读统计"固定成 plan 模式的前置节点反而是对的，不必强行工具化。**同一个项目里两种形态共存，是按场景选的，不是没想清楚。**

另一条反面教材：`ast/tools.py::database_search` 只有一行 docstring、返回裸字符串、异常直接 `raise` —— 正是我们 §3.0（三态）和 §9（测试）要避免的写法。同一个文件里 `calculator` 的 docstring 却很完整，说明**这是随手写的差异，不是规范**。

### 12.3 被证实的部分（不用改）

| 我们的选择 | 外部证据 |
|---|---|
| `ToolBox` + context 注入 | dummies 用 `ToolFactory` 闭包（工厂绑定依赖），ast 用 `configurable["user_id"]`。**三种都是主流**，我们的类型最安全 |
| 自建 `df_trace` 而不是只靠 LangSmith | ast 靠 LangSmith；但我们的评测要能 SQL 查询、离线跑，ADR-007 的理由仍成立 |
| 权限最小化（工具是唯一数据入口） | deepagents README 原话：*"trust the LLM... enforce boundaries at the tool/sandbox level, not by expecting the model to self-police"* |
| 不上下图 / 单图 + mode | 没有反例；ODR 上多代理是因为它有**并行的独立研究单元**，我们没有 |

### 12.4 ⚠️ 一条必须补的工程约束

ODR 的 `Configuration.from_runnable_config` 同时读环境变量和 `config["configurable"]` —— 说明"每请求参数"在生态里的标准位置**仍然是 `configurable`**。我们用 `context` 更类型安全，但代价是：

> **任何入口忘记传 `context`，工具就会拿不到 `toolbox`，而且是运行时才炸。**

所以 §4.3 加一条硬规矩：**graph 入口处断言 `context` 与 `context.toolbox` 非空，缺失直接 `raise`，不静默降级。**

---

## 13. 变更记录

| 版本 | 日期 | 改了什么 |
|---|---|---|
| v0.1 | 2026-11-25 | 首版：4 个工具契约、ToolBox 注入、图形状、trace 与降级、评测口径、5 条待确认决策 |
| v0.1.1 | 2026-11-25 | D2 已定：`API.md` 升 **v3.20**，`thread_id = str(conversation_id)`，`/plans/generate` 新增必填 `conversation_id`；§5 与 §7 的落库口径随之上调为"计划必须挂在会话上" |
| v0.1.2 | 2026-11-25 | **§4.2 注入方式更正**：`ToolBox` 从 `config["configurable"]` 改为 LangGraph 1.2 的 **`context` 通道**（`context_schema` + `runtime.context`）。实测：`ToolRuntime` 提供 `context` 字段；带 `runtime: ToolRuntime[Ctx]` 的工具，模型侧 schema 只含业务参数。`configurable` 只留给 `thread_id` |
| v0.1.3 | 2026-11-25 | **§4.2 `AgentContext.toolbox` 类型更正为 `Any`**：实测 `ToolBox` 前向引用 / 直接 import / `Protocol` 三种写法全炸（`tool_call_schema` 会 `model_rebuild()` 解析嵌套类型；import 会带进 `sqlalchemy`，违反 `agent/` 不碰 DB）。字段类型只能 `Any`，类型约束由 `ToolBox` 定义与测试兜 |
| v0.2.0 | 2026-11-25 | **按代码核过的两处设计更正 + 补两节**：① §3.1 **删掉 `space_id` 参数**——`df_document_chunk` / `df_document` 只有 `user_id` + `source_name`，没有空间维度，该参数实现不了（假参数导致静默漏召回）；§3.3 `list_spaces` 用途改为"提供科目清单"；② 新增 **§1.1.1 七条硬指标**（自主决策/多步/人在环/持久化/失败重规划/可观测/权限最小化）作为"是否草草过 Agent"的判据；③ §1.2 拆成「硬边界」+「有触发条件」两类，不再平铺成"明确不做"；④ 新增 **§11 与 ADR-011 的关系：检索要从前置流程改成工具（agentic RAG）**，含三步迁移路径、指标口径重开警告、ADR-012 草案 |
| v0.3.0 | 2026-11-25 | **拿真实项目对照后重审**（agent-service-toolkit 4.6k★ / agentic-rag-for-dummies 4.4k★ / open_deep_research 12.7k★ / deepagents 31.6k★ / langchain `HumanInTheLoopMiddleware`）：① 新增 **§12 参考项目对照**，6 条可直接借鉴的模式；② **§5.1 超预算改走 `fallback` 节点**（`RemainingSteps` + 交代话术），不再"剥工具硬答"；③ **§12.2 修正"全都要 agent 化"的口径**：`kb_agent` 是固定前置检索、`rag_assistant` 才是工具化 —— **chat 走 agentic，plan 模式天然该先固定读打卡**；④ §4.3 增加第 4 条硬规矩：入口必须断言 `context` 非空；⑤ §10 新增 **D6~D9**（第二个检索工具 / 澄清前置 / 上下文压缩 / HITL 四态对齐） |
| v0.3.1 | 2026-11-25 | **D6、D9 已定**：① 新增 **§3.4 `fetch_chunk_context`**（两级检索，模型按需展开），§3.1 去掉无条件回填、`hint` 教模型何时展开；⚠️ 召回指标不变但**连贯性 58.7% / 生成质量要重测**；② `API.md` 升 **v3.21**：`confirm` 的 `action` 改为 `approve` / `edit` / `reject`（`edit` 带完整 `days` 直接落库，`reject` 带理由回灌模型）；③ 工具总数 **5 个**（3 只读 + 1 二级检索 + 1 写） |
| v0.3.2 | 2026-11-25 | §3.3 `list_spaces` **删掉 `document_count`**：`df_document` 只有 `user_id` + `source_name`，文档不挂空间，按空间计篇数只能靠文件名猜（与 `space_id` 同一类错误），改为顶层真实的 `notes_total`；§3.4 标注需新增 `document_chunk_repo.get_by_id(db, user_id, chunk_id)` 且**必须带 `user_id` 过滤** |
| v0.3.3 | 2026-11-25 | **按代码评审调整分层**：① 工具错误并入 `core/exceptions.py`（`ToolError` 一族），§3.0 错误码表改为**指针**、不重复定义 code；② 新建 **`services/agent/`** 包，`toolbox.py` 迁入（与 `services/rag/` 对齐，并明确 `deepfocus.agent`=图 / `services.agent`=服务的边界）；③ `ToolBox` **不再自己开 session**，改用注入的 `telemetry` 回调（`TelemetryWriter`），本层零连接管理、`_trace` 失败只留日志 |
| v0.4.0 | 2026-11-25 | **计划能力落地（前后端共用一份 CRUD）**：① `df_study_plan` 建表 + 迁移 `f7d117f822c5`（部分唯一索引 `(user_id, week_start) where status='approved'`）；② 新增 `repositories/plan_repo.py`（含 bulk `supersede_active`、`get_latest_active`）；③ 新增 `services/plan_service.py`（save=幂等覆盖、update 只能改 approved、delete）；④ 新增 `api/v1/plans.py` + `schemas/plan.py`，`API.md` 升 **v3.22 §2.5**（4 个接口，端到端实测通过）；⑤ §3.6：Agent 计划工具**合并成 3 个**（`save_plan`/`list_plans`/`delete_plan`），并**修正 §3.5**——不再硬校验 `subject`（用户可能要开始学新科目） |
| v0.4.1 | 2026-11-25 | **修正共享层次（按用户纠正）**：共享点是 **`plan_repo`（数据库 CRUD）**，不是 `plan_service`；Agent 侧新增独立服务 **`services/agent/plan_tools.py::PlanTools`**（只认 repo，不调用户侧 service），`AgentContext` 增加 `plan_tools` 字段；`agent/tools.py` 补齐 3 个计划工具（总计 **7 个**）；留痕逻辑抽成模块级 `trace_tool_call` 供两个服务复用。端到端实测：save→superseded=0、同周再存→superseded=1、list 两版、delete、删不存在→`denied PLAN_NOT_FOUND`、清空→`empty` |
| v0.4.2 | 2026-11-25 | **`delete_plan` 加中断确认**：`agent/tools.py` 里先 `interrupt({action, plan_id, question})`，`resume=True` 才真删、`resume=False` 返回 `denied USER_CANCELLED`（新错误码，`core/exceptions.py` 定义）；实测确认与取消两条路径；记录**resume 必须重新传 `context`** 的坑。同步刷新 `toolbox.py` / `tools.py` / `services/agent/__init__.py` 的模块头注释（原来还写着"待实现/四个工具"） |
| v0.4.3 | 2026-11-25 | **按类别拆包（用户定的结构）**：`services/agent/toolbox/`（`base.py` 底座 + `notes.py` 检索 + `study.py` 统计 + `plan.py` 计划；`ToolBox` 继承三者 → **一个注入点、扁平 7 方法**）；`agent/tools/`（`notes.py` / `study.py` / `plan.py` + `ALL_TOOLS` 唯一清单）；`AgentContext` 回到**单一 `toolbox` 字段**（多字段=多一处忘传，v0.4.2 已踩过）；删除旧的 `toolbox.py` / `plan_tools.py`。全链路实测 10 步通过（含删除中断的取消路径） |
| v0.5.0 | 2026-11-25 | **§5 按「形状固定 + `Command` 路由」重制定（取代 v0.4 版形状）**：① 7 节点 / 8 条边，其中**只有 2 条静态边**（`START→dispatch`、`tools→after_tools`），其余全 `Command(goto=)`；② 新增 `approval` 节点做**唯一中断点**（写操作之前拦，对齐官方 `HumanInTheLoopMiddleware` 的 `after_model`），`approve`/`edit`/`reject` 三态映射 `API.md` v3.21；③ **删掉 `draft` 节点与 `draft` 状态字段**——草案就是 `save_plan` 的 `args`；④ 预算双闸：`tool_rounds>=4`（产品闸）+ `remaining_steps<=2`（安全闸），`recursion_limit` 显式设 22；⑤ `sources` 改走 `stream_mode="custom"`（节点 `runtime.stream_writer`），并保留流后 `aget_state` 兜底；⑥ `tool_mode` 从模块级 `TOOL_MODE` 环境变量移进 `AgentContext`，一张编译好的图支持每请求 A/B；⑦ D7 收口（不做 clarify 节点）、新增 D10。**依据**：langgraph 1.2.19 / langchain 1.5.2 实测 16 条断言，含「漏 `context_schema` 会静默丢弃 context」「工具内 interrupt 恢复后同批工具会重跑」两条新发现 |
| v0.5.1 | 2026-11-25 | **确认策略落地（用户定）：只读免确认，改/删必须确认**：① `save_plan` 加 `interrupt`——载荷 `{action:"save_plan", week_start, question, draft}`，`draft` 就是这版计划，对齐 `API.md` §2.1 `pending_approval`；拒绝返 `denied` + `USER_CANCELLED`，**一行不写**；② `delete_plan` 原有确认保留；只读的 5 个工具一律不打扰用户；③ `§5.6` 改口径：确认**先落工具层**，`approval` 暂空放行（`WRITE_TOOLS = set()`），避免用户被问两遍；D10 收口为「暂不上收」；④ 新增 `tests/unit/test_agent_tools.py`（6 条：只读不中断 ×2、保存确认/拒绝、删除确认/拒绝，用假 ToolBox，不连库不调模型）|
| v0.5.2 | 2026-11-25 | **补上 `df_study_plan.thread_id` 的空洞**：`PlanTools.save_plan` 原来写死 `thread_id=None`（注释「由接线层补」——没人补）。现在 `agent/tools/plan.py::_thread_id_from(runtime)` 从 `runtime.config["configurable"]["thread_id"]` 取，**不进工具 schema**（模型会瞎填），拒绝时仍一行不写；`toolbox.save_plan` 增加 `thread_id` 参数并透传给 `plan_repo.create`。实测（真库）：中断前 0 行 → 确认后 1 行，`thread_id` = 会话 id、`status='approved'`；新增 2 条单测（thread_id 透传、取不到时不炸）|
| v0.5.3 | 2026-11-26 | **接图后的三处修复 + 回归网**：① `chat_stream` 删掉残留的旧流式块（它没传 `context`，工具模式/旧路径**都会** `RuntimeError`；`async for ... else` 是合法语法，所以编译和既有测试都抓不到），并补回旧路径的 `sources`/`stage` 推送；② `after_tools` 收引用改用 `_current_turn(...)` 只取本轮 —— 原来扫全部 `messages`，第二轮会把上一轮的块捞回来（实测 `[11]`→`[11,12]`）；③ **chat 模式只挂只读工具**（`READ_TOOLS`），写/删只在 plan 模式挂：线程中断后再发消息，挂起的 `tool_calls` 会变成孤立消息，下一次模型调用 400；④ 新增 `tests/unit/test_chat_stream.py`（4 条，含「漏传 context 必须炸」）与 `tests/unit/test_agent_graph.py`（2 条），用 `GenericFakeChatModel`/假 ToolBox，不连库不调模型。全量 **70 passed**，precheck 16/16 |
| v0.5.4 | 2026-11-26 | **P2 收口：展开的片段也能进引用列表**：`notes.py::fetch_chunk_context` 的返回补 `source_name` / `score=0.0` / `backfilled=True`（`fetch_section_siblings` 本来就带 source_name，只是组装时没往外放）；`nodes.py` 的 `CITE_TOOLS` 放开到 `fetch_chunk_context`；`_merge_cited` 已按 chunk_id 去重，两级检索不会重复计数。实测（真库，不调模型）：`fetch_chunk_context(4378)` → `source_name='简历_苗嘉鑫.pdf'`、`score=0.0`、`backfilled=True`；端到端图跑一遍后 `cited_chunks` 三条字段齐全，可直接进 `sources`。新增 1 条图级测试（展开块计入引用 + 三个字段），全量 **71 passed** |
| v0.5.5 | 2026-11-26 | **默认链路切到 agent 自主调工具**：`.env` 加 `RAG_PREPASS=0`（改代码默认值吗？不改 —— 保留 True 作为新部署的安全回退）。真请求实测一次：模型自调 `search_notes`（`df_trace` 649ms / status=ok），`sources` 6 条先于正文、回答引用笔记内容；`kind='rag'` 不再新增。**代价注明**：没有 A/B 数据就切了（产品判断，不是指标判断，见 §11.4）；`/admin/metrics` 只聚合 `kind='rag'`，看板会在 24h 内归零（待补 tool 维度）|
| v0.5.6 | 2026-11-26 | **工具箱改为「每次调用一个 session」**：`BaseTools` 收 `session_factory`（`SessionLocal`），`async with self._session()` 包住每个方法里真正碰库的那一段；`chat_stream` 不再为工具长期持有 session，`graph.py` 撤掉 `awrap_tool_call` 串行锁。理由：ToolNode 用 `asyncio.gather` 并发跑同批工具，共用请求级 `AsyncSession` 会报 `concurrent operations are not permitted`（真机 2/3 工具 degraded）。**验证**：73 passed；真机多工具请求两个工具都 ok 且时间重叠（+3ms 起跑、各 8/10ms）；写路径 e2e（interrupt → resume）仍原子落库、`thread_id` 正确 |
| v0.5.7 | 2026-11-26 | **确认卡落地（聊天内），计划页改为手动创建**：① `save_plan` / `delete_plan` 的 interrupt 支持结构化 resume `{decision, message}`（兼容老的 True/False），拒绝理由进 `error.message` 回灌模型；`_decision_of` 统一解析。② 新增 `GET /conversations/{id}/pending`（刷新后把确认卡捞回来）+ `POST /conversations/{id}/resume`（SSE，继续出正文并落库）。③ chat 与 plan 都挂全量工具（以前 chat 只挂只读是为了防孤立 `tool_calls`，现在有 resume 兜底）；`chat_stream` 入口先 `_settle_pending` 把没人回应的中断按 reject 收尾。④ 前端：聊天内确认卡（确认 / 不要这版+理由）、计划页去掉「让 AI 重排」、加手动新建表单。⑤ 提示词纠偏：**排出一版具体安排就直接调 `save_plan`**（确认由卡片负责），不要列完草案再问「要保存吗」——实测不改这句模型只会给文字草案。**验证（真模型 + 真库）**：聊天排计划 → 确认卡（刷新后仍在）→ 点确认 → plan#19 落库 7 天；手动新建表单 → plan#20 落库；`pytest` 75 passed |
