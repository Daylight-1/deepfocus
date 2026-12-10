# DeepFocus · 接口契约 v3.45

> **前后端都按这份文档干活。改契约要双方同意。**
>
> 变更看 §8；实现顺序看 §6；**鉴权看 §7（v3.18 起所有接口都要带 token）**。
>
> ⚠️ 标题下带「状态：未实现」横幅的小节是**设计留档**，别照着接（§2.2 / §2.3）。
> 当前后端真实路由共 **39 条**（以 `src/deepfocus/api/v1/*.py` 的 `@router` 为准），
> 早先"28 条"的口径是漏数（漏了 checkins / 全局 documents / `GET /memories` / `POST /plans`）。
>
> **MCP 不在本文件范围内**：MCP 是 Agent 工具协议，不是 HTTP API；见 `docs/MCP.md`。

---

## 0. 通用约定

### 0.1 基本信息

| 项 | 值 |
|---|---|
| Base URL | `http://127.0.0.1:8000/api/v1` |
| 编码 | `application/json; charset=utf-8` |
| 鉴权（v3.18 起） | 请求头 `Authorization: Bearer <jwt>`，**除登录外全部接口必带**，详见 §7 |
| 鉴权（v3.17 及以前） | `X-User-Id: <int>`，后端直接取用不校验 —— **已废弃**，过渡安排见 §7.3 |

### 0.2 统一错误格式（普通 JSON 接口）

```json
{
  "error": {
    "code": "PLAN_NOT_FOUND",
    "message": "没有待确认的计划",
    "request_id": "req_8f3a"
  }
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `error.code` | string | 业务错误码，见下表 |
| `error.message` | string | 给人看的中文提示，可直接展示 |
| `error.request_id` | string | 本次请求编号，**必须返回** |

**错误码总表**

| code | HTTP | 含义 |
|---|---|---|
| `INVALID_INPUT` | 422 | 参数不合法（缺字段 / 类型错 / 超长），与 FastAPI 校验默认一致 |
| `USERNAME_EXISTS` | 409 | 注册时用户名已被占用（v3.19 新增） |
| `UNAUTHORIZED` | 401 | 没带 `Authorization` 头 / token 验签失败 / token 已过期 → 前端**清 token 并跳登录页**（v3.18 新增） |
| `INVALID_CREDENTIALS` | 401 | 登录时用户名不存在 / 密码错 / 账号被停用，**三者同一句文案** → 前端原地提示，不跳转（v3.18 新增） |
| `FORBIDDEN` | 403 | 身份有效但操作被禁（**预留，当前未使用**；跨租户查不到资源仍统一返回 404）（v3.18 新增） |
| `UNSUPPORTED_FORMAT` | 400 | 上传的文件类型不在白名单（`.md` / `.pdf` / `.docx` / `.pptx`） |
| `FILE_TOO_LARGE` | 413 | 上传文件超过 20 MB |
| `PARSE_FAILED` | 400 | 文件能读但解析不出文字（如扫描版 PDF）。**同步版不写 `status='failed'` 行**——用户当场看到 400 就知道了；等转异步才需要（见 ARCH ADR-009） |
| `SPACE_EXISTS` | 409 | 同一用户下空间重名 |
| `SPACE_NOT_FOUND` | 404 | 空间不存在，或不属于当前用户 |
| `CONVERSATION_NOT_FOUND` | 404 | 对话不存在，或不属于当前用户（含"所属空间不是你的"） |
| `DOCUMENT_NOT_FOUND` | 404 | 文档 id 不存在，或不属于当前用户 |
| `MEMORY_NOT_FOUND` | 404 | 记忆不存在 / 不属于当前用户 / 已软删（v3.25 补充） |
| `SUBJECT_NOT_FOUND` | 404 | 科目不存在，或不属于当前用户（v3.25 补充） |
| `CONFLICT` | 409 | 数据库唯一约束冲突（并发兜底，非业务主动判断） |
| `PLAN_NOT_FOUND` | 404 | 计划不存在，或不属于当前用户；也用于 `confirm` 的 `thread_id` 过期/已结束（⚠️ `confirm` 未实现，见 §2.3 横幅） |
| `PLAN_CONFLICT` | 409 | 计划状态冲突（如修改一份已被替换的 `superseded` 计划）（v3.22 新增） |
| `SETTING_INVALID` | 400 | 设置项不合法：Key 校验失败 / `base_url` 不是 http(s) 地址（v3.25 补充） |
| `AGENT_FAILED` | 500 | Agent 执行异常 |
| `INTERNAL` | 500 | 未捕获异常（兜底） |
| `LLM_TIMEOUT` | 504 | 模型超时 |
| `UPSTREAM_ERROR` | 502 | 依赖服务异常 |

⚠️ **`request_id` 必须返回** —— 用户报错时报这个 id，开发者按它查日志。

⭐ **归属检查规则**（适用于所有带 `{id}` 的接口）：`WHERE` 条件里必须同时带 `id` 和 `user_id`。查不到一律返回 404，**不区分"不存在"和"不是你的"**，否则等于告诉对方这个 id 真实存在。

---

## 1. 打卡（普通 JSON）

### 1.1 POST /checkins

**请求 `application/json`**

```json
{
  "date": "2026-11-03",
  "subject": "LangGraph",
  "duration_minutes": 90,
  "mood": "good",
  "note": "把子图那块看完了"
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `date` | string | ✅ | `YYYY-MM-DD`；**不能是未来日期**（schema 校验，否则 422） |
| `subject` | string | ✅ | 1~50 字。**空间内的科目名**（对齐 `df_subject.name`，见 §4.15），**不是空间名** |
| `duration_minutes` | int | ✅ | 1~1440 |
| `mood` | string | ❌ | `great` / `good` / `normal` / `tired`；**前端暂无输入入口，不传则存 `null`**（不代填 `normal`） |
| `note` | string | ❌ | ≤200 字；同上，不传存 `null` |
| `space_id` | int | ❌ | **v3.25 补充**：这条打卡属于哪个空间。不传 = 落进默认空间「默认空间」（旧库可能还叫「未分类」，服务端兼容） |

⭐ **`subject` 只是文本快照**：打卡写入**不校验**该科目是否在 `df_subject` 里，也不会自动建科目。这样改科目名不会改写历史打卡（统计口径不会被追溯修改），代价是"科目名打错"只会在数据里留下一行别的名字 —— 所以前端应让用户从科目列表里选，而不是自由输入。

⚠️ **`space_id` 目前不做归属校验**：传一个不存在/别人的 id 也会写进库（`df_study_record.space_id` 没有外键，服务层也没查）。前端只传自己空间列表里的 id；后端要堵这个口子得在 `create_checkin` 里加一次 `space_repo.get_by_id(user_id, space_id)`。

**响应 `201 application/json`**

```json
{
  "id": 128,
  "date": "2026-11-03",
  "subject": "LangGraph",
  "duration_minutes": 90,
  "mood": "good",
  "note": "",
  "created_at": "2026-11-03T18:40:00+08:00"
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | int | 记录 id |
| `date` | string | 打卡日期 |
| `subject` | string | 学习主题 |
| `duration_minutes` | int | 本次时长（分钟） |
| `mood` | string | 心情，可为 `null` |
| `note` | string | 备注，可为空串 |
| `created_at` | string | 创建时间（ISO 8601） |

### 1.2 GET /checkins?days=7

**查询参数**

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `days` | int | ❌ | 往前推的天数，默认 `7`，范围 `1~365`；越界返回 `422 INVALID_INPUT` |
| `space_id` | int | ❌ | **v3.25 补充**：只统计这个空间；不传 = 全部空间（旧行为，跨空间混算） |

⚠️ **给了 `space_id` 时，`summary` 与 `records` 都只算这个空间**；热力图/连续天数据此重算。不传时和以前一样是全空间的合计 —— 空间化之后前端应始终带上当前空间，否则"今日专注"会把别的空间的时长也算进来。

**响应 `200 application/json`**

```json
{
  "records": [
    {
      "id": 128,
      "date": "2026-11-03",
      "subject": "LangGraph",
      "duration_minutes": 90,
      "mood": "good",
      "note": ""
    }
  ],
  "summary": {
    "total_minutes": 420,
    "days_active": 5,
    "streak": 3,
    "by_subject": [{ "subject": "LangGraph", "minutes": 240 }],
    "by_date": [
      { "date": "2026-10-28", "minutes": 60 },
      { "date": "2026-10-29", "minutes": 0 }
    ]
  }
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `records` | array | 区间内的打卡明细 |
| `summary.total_minutes` | int | 区间总时长（分钟） |
| `summary.days_active` | int | 有记录的天数 |
| `summary.streak` | int | 连续打卡天数（截至今天） |
| `summary.by_subject` | array | 按科目聚合的时长，降序 |
| `summary.by_date` | array | 按日期聚合的时长 |

⚠️ **`by_date` 必须补齐无记录的日期（`minutes: 0`）**，前端画热力图直接用它，不再自己补零。

---

## 2. 计划（SSE 流式）

> 这两个接口都会调 LLM，耗时 10~30 秒，用 SSE 边跑边推。

### 2.1 SSE 通用约定

| 项 | 规则 |
|---|---|
| Content-Type | `text/event-stream; charset=utf-8` |
| 格式 | 每条事件 `data: <json>\n\n`（⚠️ 两个换行） |
| 心跳 | 每 15 秒推 `data: {"type":"ping"}\n\n`，防止代理断连 |
| 结束 | 最后推 `data: {"type":"end"}\n\n`，前端收到后主动 `close()` |
| 错误 | 中途出错推 `data: {"type":"error","code":"...","message":"..."}\n\n`，然后 `end` |

**事件类型总表（用 `type` 字段区分）**

| type | 时机 | 载荷 |
|---|---|---|
| `stage` | 执行中，可多次 | `stage` + `message`（中文进度） |
| `quiz` | `{"type":"quiz","conversation_id":93,"items":[{"id":12,"stem":"…","options":["…","…","…","…"]}]}` | **v3.34 新增**：AI 出题卡片。`items` 里**没有 `answer_index`**（防泄题），作答走 `POST /questions/{id}/answer`；前端渲染成可直接点的卡片 |
| `pending_approval` | 中断，等用户确认 | `thread_id` + `revision_round` + `question` + `draft` |
| `approved` | 计划已生效 | `plan_id` + `plan` |
| `ping` | 心跳 | 无 |
| `error` | 出错 | `code` + `message` |
| `end` | 流结束 | 无 |

**`stage` 取值（前端可用固定文案，不必依赖 `message`）**

| stage | 含义 |
|---|---|
| `reading` | 读取打卡数据 |
| `analyzing` | 分析薄弱点 |
| `drafting` | 生成草案 |
| `saving` | 保存计划 |
| `revising` | 按意见重排 |

> ⚠️ **本节是「计划流」的设计约定，别当全站 SSE 规范用**（v3.25 注）。当前真正在跑的 SSE 只有 §4.8（聊天）和 §4.6.1 的 `resume`，
> 它们的 `type` 有 `title` / `thought` / `stage` / `sources` / `quiz` / `delta` / `pending_approval` / `error` / `end` ——
> **没有 `ping` 心跳；`error` 是 2026-12-01 补的事件**（服务层把 setup / 图执行失败兜成可见错误，见 §4.8）。

### 2.2 POST /plans/generate

> ⚠️ **状态：未实现（2026-11-26 改道）**。计划生成不再走独立接口，改为对话内确认卡：见 §4.6.1。
> 本节的 `thread_id` 语义与「生成→待确认→生效」流程**仅作设计留档** —— 后端没有这个路由（`api/v1/plans.py` 里没有任何 `generate`）。
> 改道原因：计划页不再做 AI 生成入口，用户在聊天里说「帮我排下周」，模型调 `save_plan` 工具 + 前端弹确认卡；生成、确认、落库全在同一条对话流里（`docs/AGENT.md` D10 与 §5.9 P3）。

**⭐ `thread_id` 的语义（v3.20 澄清，与 ADR-007 / ARCH §4.3 对齐）**

- **一个对话 = 一个 thread**：`thread_id = df_conversation.thread_id`（UUID hex），**不等于** `str(conversation_id)` ——
  自增 id 可能被序列回退复用，直接用会串会话（2026-12-01 修正，迁移 `a7b8c9d0e1f2`）。
- **Plan 是同一张图里的一个 `mode`**，不是第二张图。中断态只属于这个会话。
- 前端把 `pending_approval` 里拿到的 `thread_id` **原样**带回 `/plans/confirm`，不要自己拼。
- ⚠️ 旧示例里的 `plan-u1-20261109-a3f2` 已作废 —— 那种"计划独立 thread"的写法会和会话的 checkpoint 抢同一个 thread（ADR-007 记的反例）。

**请求 `application/json`**

```json
{ "conversation_id": 17, "week_start": "2026-11-09" }
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `conversation_id` | int | ✅ | 计划挂在哪次对话里（= `thread_id` 的来源）。⚠️ 必填，不接受服务端隐式建会话：`df_conversation` 有 `space_id` 外键，隐式建会话就得替用户猜空间，猜错等于把计划塞进不相干的学习主题 |
| `week_start` | string | ✅ | 计划起始周（`YYYY-MM-DD`，通常是周一） |

**响应 `200 text/event-stream`**

```
data: {"type":"stage","stage":"reading","message":"正在读取最近 7 天打卡…"}

data: {"type":"stage","stage":"analyzing","message":"分析薄弱科目…"}

data: {"type":"stage","stage":"drafting","message":"生成计划草案…"}

data: {"type":"pending_approval","thread_id":"8e8822c2369b3a5549229211dd92a123","revision_round":0,"question":"这样安排行吗？你最近 LangGraph 掉了两天，我放到了周一和周六。","draft":{"week_start":"2026-11-09","days":[{"date":"2026-11-09","dow":"周一","items":[{"subject":"LangGraph","minutes":90,"reason":"中断章掌握一般，补一次"}]}],"note":"总计 8.2 小时"}}

data: {"type":"end"}
```

⭐ `thread_id` 就是请求里的 `conversation_id` 转成字符串（这里 `17`），**前端原样保存、原样回传**。

⭐ 若 AI 认为无需确认，把 `pending_approval` 换成：

```
data: {"type":"approved","plan_id":42,"plan":{"week_start":"...","days":[...],"note":"..."}}
```

### 2.3 POST /plans/confirm

> ⚠️ **状态：本路由未实现（2026-11-26 改道）**。确认动作已并入对话：`POST /conversations/{id}/resume`（§4.6.1）。
> 本节的 `thread_id` / 三态契约**仅作设计留档** —— 后端没有这个路由。
>
> ✅ **2026-11-28 补记：三态已在 `resume` 上落地**（不是这个路由）：
> `decision` 现在支持 `approve` / **`edit`** / `reject`，`edit` 带 `days`（用户改后的整份条目），
> 工具层校验后**直接落库、不再调模型**。改的是 `ResumeIn`（`schemas/conversation.py`）、
> `_parse_decision`（`agent/tools/plan.py`）、`resume_stream`（`conversation_service`）与前端确认卡。

> **v3.21**：`action` 对齐 LangChain v1 `HumanInTheLoopMiddleware` 的三态。原来的 `revise` 拆成两条——
> **想直接改计划** → `edit`；**只是想换一版、让模型重排** → `reject` + 理由（理由会回灌给模型）。

**请求 `application/json`**

```json
{
  "thread_id": "8e8822c2369b3a5549229211dd92a123",
  "action": "reject",
  "message": "周三晚上我真的没空，周日下午可以加两小时"
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `thread_id` | string | ✅ | 上一轮 `pending_approval` 里拿到的（`df_conversation.thread_id`，UUID hex），**原样回传，不要自己拼** |
| `action` | string | ✅ | `approve` / `edit` / `reject` |
| `days` | array | ⚠️ | `edit` 时必填：用户改完的**完整**计划，结构同 `draft.days`（不是增量补丁，避免"合并逻辑"变成第二个真相源） |
| `message` | string | ⚠️ | `reject` 时必填，≤200 字。会被当作"用户拒绝理由"回灌给模型 |

**响应 `text/event-stream`**

- `action=approve` → `stage(saving)` → `approved` → `end`
- `action=edit` → `stage(saving)` → `approved` → `end`（**直接落库改后的 `days`，不再生成一轮**——用户已经改完了，再让模型重写一遍只是浪费一次调用和一次抖动）
- `action=reject` → `stage(revising)` → `pending_approval`（`revision_round` +1）→ `end`

⚠️ `thread_id` 过期或已 approve → 推 `error` + `code: PLAN_NOT_FOUND`，然后 `end`。

⚠️ **已知限制（v3.20 记录）**：`thread_id` 只活在当次 SSE 连接里。**页面刷新后就拿不回去了** —— 此时前端应拿同一个 `conversation_id` 重新调 `POST /plans/generate`；实现必须保证「同一会话里未确认的草案被新草案覆盖」，不会冒出第二份待确认计划。

### 2.4 GET /plans/current

**查询参数**

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `space_id` | int | ❌ | **v3.25 补充**：只看这个空间；不传 = 跨空间取 |

⭐ 口径（**2026-11-28 改，按天算之后**）：优先取**覆盖今天**的那份 `approved`；没有就取最近的未来计划；再没有取最近一份过去的。
（旧口径是「按 `week_start` 倒序取第一条」，会挑到起始日更晚但已经过期的计划 —— 实测踩过。）

> 旧的描述：按 `week_start` 倒序取第一条 `approved`。用户提前排了下周的计划时，`current` 会直接是下周那份（这是刻意的，否则"我下周的计划呢"要看两次）。

**响应 `200 application/json`**

```json
{
  "plan_id": 42,
  "week_start": "2026-11-09",
  "days": [{ "date": "2026-11-09", "dow": "周一", "items": [] }],
  "note": "总计 8.2 小时",
  "created_at": "2026-11-03T18:45:00+08:00"
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `plan_id` | int \| null | 当前生效计划 id，**无计划时为 `null`** |
| `week_start` | string | 计划起始周 |
| `days` | array | 计划正文（结构与 `draft` 相同） |
| `note` | string | 备注 / 汇总 |
| `created_at` | string | 创建时间 |

⚠️ **没有生效计划时返回 `{"plan_id": null}`，不要 404。**

⚠️ **只返回 `approved` 的计划**（v3.20 澄清）：`pending_approval` 阶段的草案**不在这里出现** —— 草案只活在会话 checkpoint 里，不落 `df_study_plan`（理由见 `docs/AGENT.md` §7）。前端要显示"待确认的草案"，只能靠当次 SSE 的 `pending_approval` 事件。

### 2.5 计划 CRUD（用户直接读写，不经过模型）

> ⭐ **2026-11-28：计划按「天」算，不按周。**
> - 请求字段 `start_date`（`YYYY-MM-DD`，**不必是周一**）；响应里仍叫 `week_start`（DB 列名历史原因，语义 = 起始日）
> - `days` 数量 **1~31**：用户说「一个月」就是 30 天
> - 每项 `PlanItem` 新增 `steps`（2~4 条具体动作）与 `refs`（1~3 个笔记文件名）；`detail` 上限 160 → **300**
> - 每天 ≤6 项、单日 ≤480 分钟、单项 15~240 分钟（不变）
> - `days` 必须按日期升序、不重复，且落在起始日之后 31 天内

> **v3.22 新增**。与 §2.2 / §2.3 的区别：那两个是 **AI 生成**（SSE + 中断确认）；这里是前端直接读写。
> 两条路都落到 `services/plan_service.py`，所以数据永远一致；Agent 的工具也调同一个 service。

**`PlanOut` 结构**（下面所有接口共用）

```json
{
  "plan_id": 42,
  "week_start": "2026-12-07",
  "days": [{ "date": "2026-12-07", "dow": "周一",
             "items": [{ "subject": "LangGraph", "minutes": 90, "reason": "补中断章" }] }],
  "note": "总计 1.5h",
  "status": "approved",
  "created_at": "2026-11-25T21:15:10+08:00",
  "space_id": 3
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `status` | string | `approved`（生效）/ `superseded`（被替换的历史版本） |
| `space_id` | int | **v3.36 补充**：计划所属空间；前端不用再靠"请求时带了哪个 space_id"猜 |

#### 2.5.1 GET /plans

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `limit` | int | — | 默认 20，范围 1~100 |
| `space_id` | int | — | **v3.25 补充**：只看某个空间的计划；不传 = 全部（会把各空间的计划混在一张列表里） |

⚠️ 计划是**按空间隔离**的（`df_study_plan.space_id`，部分唯一索引是 `(user_id, space_id, week_start)`）。
**v3.36 起 `PlanOut` 返回 `space_id`**，前端可以据此区分归属；仍然建议列表请求始终带 `space_id`。

**响应 `200 application/json`**：`PlanOut` 数组，按 `week_start` 倒序，**含历史 `superseded`**。

#### 2.5.2 POST /plans

**请求**

```json
{ "start_date": "2026-12-07",
  "space_id": 3,
  "days": [{ "date": "2026-12-07", "dow": "周一",
             "items": [{ "subject": "LangGraph", "minutes": 90, "reason": "补中断章",
                         "steps": ["读第 4 章", "做 3 道中断题"], "refs": ["04_中断.md"] }] }],
  "note": "总计 1.5h" }
```

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `start_date` | string | ✅ | `YYYY-MM-DD`，**不必是周一**（按天算） |
| `space_id` | int | — | **v3.36 补充**：计划所属空间；不传=默认空间。传了必须属于当前用户，否则 `404 SPACE_NOT_FOUND` |
| `days` | array | ✅ | 1~31 项；每项 `items[].minutes` 15~240；**单日合计 ≤ 480**；日期严格递增、落在起始日后 31 天内 |
| `note` | string | — | ≤120 字 |

⚠️ **幂等**：同一 `(space_id, start_date)` 已有生效计划时，旧计划转 `superseded`，再插入新的一份（**不会堆出多份**）。

⚠️ **v3.36 修复**：`PlanCreate` 已补 `space_id`，`plan_service.save_plan` 会做归属校验并透传；
此前"通过 HTTP 建的计划永远进默认空间"的缺口关闭。前端建计划的字段也从误用的 `week_start`
改回契约里的 `start_date`（否则直接 422）。

**响应 `201`**：新的 `PlanOut`。

#### 2.5.3 PATCH /plans/{plan_id}

请求体只接受 `days` / `note`，都可选（只传要改的）。**`start_date` / `space_id` 不可改** ——
要换起始日或空间就新建一份（同 `(space_id, start_date)` 会覆盖旧版）。

| 情况 | 结果 |
|---|---|
| 计划不存在 / 不属于你 | `404 PLAN_NOT_FOUND` |
| 计划已被替换（`superseded`） | `409 PLAN_CONFLICT`——改历史版本没有意义，要回到旧版就再 POST 一次 |
| `days` 日期倒序 / 重复 / 超出起始日后 31 天 | `422 TOOL_ARGS_INVALID` |

⚠️ **v3.36**：PATCH 改 `days` 后会按条目里的 `subject` **重新推断科目归属**（和 POST 一致）。

**响应 `200`**：更新后的 `PlanOut`。

#### 2.5.4 DELETE /plans/{plan_id}

**响应 `204`**，无正文。不存在/不属于你 → `404 PLAN_NOT_FOUND`。

---

### 2.6 题库（AI 出题 / 作答 / 错题本，2026-11-28）

> 题是 **AI 从你的笔记出的**：抽该科目 12 段笔记片段 → 结构化输出（题干 / 4 选项 / 答案 / 解析 / 出处 /
> 知识点标签）→ 落库。
> 答错自动进错题本；掌握度 0~3，间隔复习 `1/3/7/14/30/60` 天（答错 → 明天）。
>
> **2026-11-30**：题目新增 `question_type`、`knowledge_tags`、结构化 `answer`；已支持
> `single` / `multiple` / `true_false` / `fill` / `short` / `calc`（多选、填空全对才算对；
> 判断答案是 true/false；简答/计算按 rubric 采分点给部分分，得分率 ≥80% 才算答对；
> 计算题最终答案先用 SymPy 校验，不等价直接判错）。
> 填空/简答/计算已支持。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/spaces/{space_id}/questions/generate` | 出题。body `{subject_id?, count(1~10), topic?, types?}`；`types` 默认 `["single"]`，可选 `single/multiple/true_false/fill/short/calc`，数量按题型均分 |
| GET | `/questions?space_id&subject_id&question_type&tag&limit` | 题库列表（含答案与解析）；`tag` 按知识点包含匹配 |
| GET | `/questions/tags?space_id&subject_id` | 知识点标签 + 题数，给筛选器用 |
| POST | `/questions/{id}/answer` | 作答。body：`{choice}` 单选 / `{choices}` 多选 / `{value}` 判断 / `{text}` 填空或简答 / `{blanks}` 多空填空 / `{text, final}` 计算 → `{correct, answer_index, question_type, answer, explanation, mastery, attempt_id, score?, max_score?, feedback?, points?, final_ok?}` |
| DELETE | `/questions/{id}` | 删题（`df_mistake` 外键级联，错题记录一起删）→ `204` |
| GET | `/mistakes?space_id&subject_id&mastery_max&limit` | 错题本（按掌握度升序） |
| GET | `/mistakes/due?space_id&subject_id` | 今天该复习的（`next_review_at` 为空或已到点） |
| DELETE | `/mistakes/{id}` | **只移出错题本**（题目仍保留在题库）→ `204` |

`answer` 按题型：

```json
single:      {"index": 2}
multiple:    {"indices": [0, 2]}
true_false:  {"value": true}
fill:        {"blanks": [["B+树", "B+ 树"]]}
short:       {"reference": "...", "rubric": [{"point": "...", "score": 2}], "max_score": 7}
calc:        {"reference": "...", "rubric": [...], "max_score": 7, "final_answer": "49;9.8;3"}
```

⚠️ **多选/填空全对才算对**；简答/计算按 rubric 给分，`score/max_score/feedback/points` 随判分结果返回，
`attempt_id` 用于聊天讲评读取这次判分（避免重复调模型）。计算题多结果用分号分隔（`49;9.8;3`），
`final_ok` 是 SymPy 对最终答案的校验结果（true/false/null）。

`QuestionOut` 关键字段：

```json
{
  "id": 42,
  "question_type": "single",
  "stem": "……",
  "options": ["A…", "B…", "C…", "D…"],
  "answer_index": 2,
  "answer": {"index": 2},
  "knowledge_tags": ["B+树", "索引"],
  "explanation": "……",
  "source_heading": "……"
}
```

⭐ 两种删除语义不同：**删题** = 这题不要了；**移出错题本** = 这题我会了、别再提醒。

### 2.7 科目总览（侧栏两级列表的数据源，2026-11-28）

`GET /spaces/{space_id}/subjects/overview` → 每个科目的条数与未分类：

```json
[{"id": 7, "name": "LangGraph", "conversations": 1, "documents": 26, "plans": 2, "questions": 8},
 {"id": null, "name": "未分类", "conversations": 19, "documents": 5, "plans": 2, "questions": 0}]
```

> 计数**只算本空间**；计划数含历史版本（和计划页列表一致）。
> 前端三个侧栏（对话 / 资料 / 计划）的计数都从这里取，不能从"已过滤的列表"算。

---

## 3. 用户偏好

### 3.1 GET /profile

**响应 `200 application/json`**

```json
{
  "user_id": 1,
  "nickname": "小鑫",
  "preferences": [
    { "key": "学习时段", "value": "晚上 20:00–22:00" },
    { "key": "避开", "value": "周三晚上" }
  ]
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `user_id` | int | 用户 id |
| `nickname` | string | 昵称 |
| `preferences` | array | 键值对列表，供前端展示 |

⭐ 数据来自 LangGraph `store`（`namespace = ("preferences", user_id)`），Agent 生成计划时读同一份。

---

## 4. 学习空间与对话（v3 新增）

> 前端目前的 localStorage 结构就是这组接口的需求说明书：
> `df.spaces`（空间列表）→ 空间接口；`df.convs[空间名] = [{id,title,when,msgs:[{who,text,when}]}]` → 对话与消息接口。
> 前端切到真接口时，把读写 localStorage 换成 fetch 即可，数据形状一致。

### 4.1 GET /spaces

**响应 `200 application/json`**（按创建时间倒序）

```json
[{ "id": 1, "name": "LangGraph", "created_at": "2026-11-04T10:00:00+08:00" }]
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | int | 空间 id |
| `name` | string | 空间名 |
| `created_at` | string | 创建时间 |

### 4.2 POST /spaces

**请求 `application/json`**

```json
{ "name": "数据结构" }
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | string | ✅ | 1~12 字，同一用户下不能重名 |

**响应 `201 application/json`**

```json
{ "id": 3, "name": "数据结构", "created_at": "2026-11-04T10:00:00+08:00" }
```

⚠️ 重名返回 `409 SPACE_EXISTS`。

### 4.3 DELETE /spaces/{space_id}

**路径参数**

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `space_id` | int | ✅ | 要删除的空间 id |

**响应**

| 情况 | 返回 |
|---|---|
| 删除成功 | `204`，无响应体 |
| 空间不存在 / 不属于当前用户 | `404`，`SPACE_NOT_FOUND` |

⭐ 级联删除该空间下的对话与消息（外键 `ON DELETE CASCADE`）。
⚠️ **只删自己的**：`WHERE id = ? AND user_id = ?`；删别人的和删不存在的都返回 404。

### 4.4 GET /spaces/{space_id}/conversations

**路径参数**

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `space_id` | int | ✅ | 空间 id |

**响应 `200 application/json`**（按创建时间倒序，前端侧栏直接用）

```json
[{ "id": 91, "title": "检查点和 thread_id 什么关系", "created_at": "2026-11-10T21:12:00+08:00" }]
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | int | 对话 id |
| `title` | string | 对话标题 |
| `created_at` | string | 创建时间 |

⚠️ `404 SPACE_NOT_FOUND`：**先校验空间归属，再查对话**。只按 `space_id` 查会让别人看到你空间下的对话列表。

### 4.5 POST /spaces/{space_id}/conversations

**请求 `application/json`**

```json
{ "title": "检查点和 thread_id 什么关系" }
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | string | ❌ | 1~30 字；**不传则默认「新对话」**，发首条消息时由服务端自动改名（见 §4.7） |

直接发空对象 `{}` 也可以，等价于"标题交给服务端生成"。

**响应 `201 application/json`**

```json
{ "id": 92, "title": "新对话", "created_at": "2026-11-10T21:12:00+08:00" }
```

⭐ **前端新建对话时不必传 title**——标题由服务端在收到首条消息后生成（规则：取消息前 14 字），规则只维护一处；以后升级为 LLM 起名时，接口形状不变。

⚠️ `404 SPACE_NOT_FOUND`：写入前先校验空间归属。

### 4.6 GET /conversations/{conversation_id}/messages

**路径参数**

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `conversation_id` | int | ✅ | 对话 id |

**响应 `200 application/json`**（按 id 升序，即时间顺序）

```json
[
  { "id": 1, "role": "user", "content": "...", "created_at": "2026-11-10T21:12:30+08:00" },
  { "id": 2, "role": "assistant", "content": "...", "created_at": "2026-11-10T21:12:35+08:00" }
]
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | int | 消息 id |
| `role` | string | `user` / `assistant`（**v3.25 更正**：原文档写成 `auth.py`，是笔误） |
| `kind` | string | `chat`（普通聊天）/ `tool`（工具消息），默认 `chat` |
| `interrupted` | bool | 这条 assistant 消息是否被用户中断（流被 `close()` 打断时为 `true`），默认 `false` |
| `content` | string | 消息正文 |
| `sources` | array \| null | **v3.16 新增**：这条 assistant 消息当时引用的 chunk 明细，结构同 §4.8 `sources` 事件；`null` = 用户消息或无召回 |
| `meta` | object | 前端附加数据（`df_message.meta`）：`quiz`（出题卡片）、`explain`（讲评）、**`skill`（2026-12-08 新增：这一轮加载的技能名，user 与 assistant 两侧都写）** |
| `created_at` | string | 创建时间 |

⚠️ `404 CONVERSATION_NOT_FOUND`：对话不存在、不是你的，或所属空间不是你的（**连查两级：conversation → space → user**）。
⭐ 第一阶段不分页（单个对话消息量可控）；消息过千时加 `?before_id=` 游标分页，届时契约升级。

### 4.6.1 确认卡（对话内）：`GET /conversations/{id}/pending` + `POST /conversations/{id}/resume`

> **v3.23 新增（2026-11-26）**。AI 在聊天里要**写库**（存/删计划）时会 `interrupt` 停住，
> 前端弹确认卡；这两只接口是「查有没有待确认」和「点完确认继续跑」。

**`GET /conversations/{id}/pending` → `200`**

```json
{"pending": {"action": "save_plan", "week_start": "2026-11-30",
             "question": "确认保存「2026-11-30」这一周的计划吗？",
             "draft": {"week_start": "2026-11-30", "days": "[PlanDay]", "note": "..."},
             "thread_id": "8e8822c2369b3a5549229211dd92a123"}}
```

没有待确认时返回 `{"pending": null}`。

**载荷取决于被拦下的工具**（`action` 字段区分）：

| `action` | 额外字段 | 说明 |
|---|---|---|
| `save_plan` | `week_start` + `question` + `draft{week_start, days, note}` | 存/覆盖某一周的计划；`draft` 可直接渲染成计划卡 |
| `delete_plan` | `plan_id` + `question` | 删计划；**没有 `draft`**，前端按 `plan_id` 显示"要删 #42" |
| `write_note` | `title` + `subject` + `question` + `draft{title, subject, exists, chars, preview}` | 写/覆盖笔记；`subject` 是确认时的目标科目名（空 = 当前对话科目） |

⭐ 三种载荷都带 `thread_id`（UUID hex）。为什么需要它：中断只活在 checkpoint 里，SSE 那条流结束就没了；用户刷新/切走再回来，
消息列表里没有卡片（中断时没产出正文）——不查一次就永远点不了。

**`POST /conversations/{id}/resume`（SSE，事件表同 §4.8；⚠️ 不会推 `title`——改名只发生在发新消息那一步）**

```json
{"decision": "approve"}
{"decision": "edit", "days": "[PlanDay]"}
{"decision": "reject", "message": "周三别排，我那天最累"}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `decision` | string | ✅ | **`approve` / `edit` / `reject`**（`Literal`，其他值 422） |
| `message` | string | ❌ | ≤200 字；`reject` 时是给模型的理由（会回灌，它据此重排）。`approve`/`edit` 时忽略 |
| `days` | array | ❌ | **仅 `edit` 用**：用户改后的整份条目（结构同 `save_plan` 的 `days`，1~31 项） |

| decision | 图里发生什么 |
|---|---|
| `approve` | 恢复中断 → 工具真落库 → 模型回一句「已保存」 |
| **`edit`** | 恢复中断（带 `days`）→ 工具**校验后用用户给的条目落库，不再调模型** → 模型回一句「已保存」 |
| `reject` | 恢复中断（带理由）→ 工具返回 `denied` + 理由 → 模型按理由重排 → 再弹一次确认卡 |

⭐ **`edit` 是 2026-11-28 补上的**（原缺口）：用户在卡片上直接改每项的分钟数，提交后
**不会**触发模型重排（省一轮调用、也不会改到别处）。仍过工具层校验：
单项 ≤240 分钟、单日合计 ≤480 分钟、`week_start` 仍须周一；超限返回 `denied` 并把具体原因写进
`error.message`（不是含糊的"格式错误"）。

⚠️ `edit` 只允许改**条目**，不允许改 `week_start` 和 `action`（改周一是另一回事，走 reject 重排）。

⚠️ `resume` 会**继续产出正文**（"已保存"），所以是 SSE 不是普通 JSON；这段正文同样会落库。
⚠️ 用户不点确认、直接发下一条消息时，服务端先按 `reject` 把悬挂中断收尾（避免孤立 `tool_calls` 让下次模型调用 400）。

### 4.6.2 用户设置与自带模型 Key（BYOK）

> **v3.24 新增（2026-11-26）**。用户可以在「设置」页填自己的模型 Key，
> 之后对话与排计划都走他自己的额度；不填则回落服务端默认 Key。

**`GET /settings/account` → `200`**

```json
{"user_id": 1, "username": "demo_user", "created_at": "2026-11-24T10:00:00+08:00"}
```

| 字段 | 说明 |
|---|---|
| `user_id` / `username` | 当前登录账号；`user_id` 与 token 里的 `sub` 是同一个值 |
| `created_at` | 注册时间；用户行查不到时为 `null`（理论上不会，token 有效就说明人有） |

**`GET /settings/llm` → `200`**（v3.25 补 `enabled_models` / `model_group`）

```json
{"configured": true, "source": "user", "api_key_mask": "sk-a…1234",
 "base_url": null, "model": "qwen3.7-plus",
 "enabled_models": ["qwen3.7-plus", "qwen3-max"], "model_group": "阿里"}
```

| 字段 | 说明 |
|---|---|
| `configured` | 是否已配置自己的 Key |
| `source` | `user` = 用你的；`server` = 服务端默认 |
| `api_key_mask` | **永远只回掩码**，接口不返回明文 |
| `base_url` | 自定义 OpenAI 兼容地址；`null` = 用服务端默认 |
| `model` | 模型名；`null` = 服务端默认。**即使没配 Key 也会生效** |
| `enabled_models` | **v3.25 新增**：勾选启用的模型 id 列表（聊天框菜单只列这些）。去重保序；空数组 = 一个都没勾，前端要回落到 `model` |
| `model_group` | **v3.25 新增**：这批模型的标签（如「阿里」），聊天框按它分组显示；`null` = 不分组 |
| `warning` | 可选：Key 解不开（服务端密钥变更）时提示重填 |

**`PUT /settings/llm`**（请求体全部可选）

```json
{"api_key": "sk-...", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
 "model": "qwen3.7-plus", "enabled_models": ["qwen3.7-plus"], "model_group": "阿里"}
```

| 字段 | 类型 | 约束 / 语义 |
|---|---|---|
| `api_key` | string | ≤255；传非空会**先拿它真发一次最小请求**，失败 400 `SETTING_INVALID` 且不落库；传空串 = 清 Key |
| `base_url` | string | ≤255；必须是 `http(s)` 且有 host，否则 400 `SETTING_INVALID`；末尾 `/` 会被去掉 |
| `model` | string | ≤80；空串 = 回落服务端默认 |
| `enabled_models` | string[] | 服务端**去重保序 + 裁掉空串**后落库，前端不必自己洗 |
| `model_group` | string | ≤40；空串 = 清成 `null` |

- 字段传 `null` / 省略 = 不改；**传空串 = 清空并回落默认**；清空 Key 用 `DELETE`
- `model` / `enabled_models` 在**没有自带 Key 时同样生效**（服务端 Key + 你的偏好）
- 保存前会用一次最小请求校验 Key；失败返回 `400 SETTING_INVALID`，不落库
- Key 以 Fernet 密文入库（密钥由 `JWT_SECRET` 派生）

**`DELETE /settings/llm` → `200`**

清空自己的 Key（连带 `base_url` / `model`），回落服务端默认。
⚠️ **只清密钥类字段，不清偏好**：`enabled_models` / `model_group` 留在库里（`model` 随 Key 一起清，见上一行）。
⚠️ 但这个接口的返回体是**硬编码的默认视图**（`model: null`、`enabled_models: []`、`model_group: null`），
和库里实际保留的值不一致 —— 想要真实值要紧接着再 `GET /settings/llm`。前端别拿 DELETE 的返回当状态源。

**`GET /settings/models/available` → `200`**（v3.25 补）

**用当前生效的 Key 真打一次 `GET {base_url}/models`**，把供应商那边真实存在的模型列出来。

```json
{"count": 2, "models": ["qwen3-max", "qwen3.7-plus"], "source": "user",
 "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1"}
```

| 字段 | 说明 |
|---|---|
| `models` | 供应商返回的模型 id，**去重 + 字典序**；前端拿它填「勾选启用的模型」 |
| `count` | `models.length` |
| `source` | 这次探测实际用的 Key 来源（`user` / `server`） |
| `base_url` | 实际请求的地址，排查用 |

⭐ 为什么不在本地维护一份「我的模型」：换 Key 或供应商上新模型时列表必须立刻跟着变。代价是**每次都真打上游**（15 秒超时），
所以别在页面加载时无脑调 —— 放在用户点开模型选择器时调，并自己缓存一小会儿。
⚠️ 失败（没 `base_url` / 上游 4xx / 超时）统一 400 `SETTING_INVALID`，`message` 带上游原文片段，用来分清"Key 错了"还是"网络不通"。

### 4.7 DELETE /conversations/{conversation_id}

**路径参数**

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `conversation_id` | int | ✅ | 要删除的对话 id |

**响应**

| 情况 | 返回 |
|---|---|
| 删除成功 | `204`，无响应体 |
| 对话不存在 / 不属于当前用户 | `404`，`CONVERSATION_NOT_FOUND` |

⭐ 级联删除该对话下的消息（`df_message.conversation_id` 外键 `ON DELETE CASCADE`）。
⚠️ **只删自己的**：`WHERE id = ? AND user_id = ?`（用户 id 经 `df_space` 关联），删别人的和删不存在的都返回 404。

### 4.7.9 POST /conversations/{conversation_id}/quiz-followup（SSE，2026-11-28）

用户答完 AI 出的题 → 让模型讲解这道题。

**请求 `application/json`**

```json
{"answers": [
  {"question_id": 42, "choice": 1},
  {"question_id": 43, "choices": [0, 2]},
  {"question_id": 44, "value": true}
]}
```

| 字段 | 说明 |
|---|---|
| `answers` | 一轮卡片的作答列表（1~20 条） |
| `question_id` | 题目 id（`quiz` 事件里的 `id`） |
| `attempt_id` | `/questions/{id}/answer` 返回的作答记录 id；有它时简答讲评直接读本次判分，不再调模型 |
| `choice` / `choices` / `value` / `text` / `blanks` | 五选一：单选 / 多选 / 判断 / 填空或简答 / 多空填空（判分已由 `POST /questions/{id}/answer` 完成） |

**响应**：SSE，事件表同 §4.8（`thought` / `delta` / `quiz` / `end`）。

⭐ **一次回复里既有讲解、又有 1 道新题**：先推 `quiz`（新卡）再推正文 `delta`，二者挂在同一条助手消息上。
⭐ **讲评写到「卡片所在那条 assistant 消息」的 `meta.explain`**（不拼进正文）：
   `content` 不含讲评、`meta.explain` 单独存 —— 否则刷新后正文和 `explain` 各渲染一次，同一段讲评显示两遍。
   目标消息按 `meta.quiz` 里的题目 id 定位，不是「最后一条」（用户可能出完题先聊别的再回来答题）。
⭐ 讲评路由同样走 `try/finally + asyncio.shield` 落库，先写库再推 `end`；讲评前先 `_settle_pending` 收尾挂起中断。
⭐ **不产生用户消息**：`df_message` 里只多一条 assistant。
讲解所需的"题目 / 学生选择 / 正确答案 / 参考解析"由后端作为**系统上下文**注入本轮
（`state["quiz_feedback"]`），不写进对话历史 —— 否则用户会看到一条像提示词的"用户消息"。

⚠️ 这一轮**不走决策层**：`chat_model` 检测到 `quiz_feedback` 直接进 `write_answer`，
用专门的讲评提示词（`agent/prompts/quiz.py::QUIZ_EXPLAIN_SYSTEM`），且**不带历史消息** ——
带历史时模型会顺着"出了题、去卡片作答"的话头继续讲，而不是讲这道题。

---

### 4.8 POST /conversations/{conversation_id}/messages（SSE）

**聊天主接口，整个项目的 LangGraph 主战场。**

流程：用户消息**先落库** → LangGraph 生成（检索空间资料 → 流式回答）→ 生成完毕后 assistant 消息**落库**。

**请求 `application/json`**

```json
{ "content": "/study-plan 帮我排这周", "skill": "study-plan" }
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `content` | string | ✅ | 用户消息正文，**1~2000 字**（超了 422 `INVALID_INPUT`） |
| `skill` | string | — | **2026-12-08 新增**：本轮加载的技能名（≤64）。不传时按正文开头的 `/技能名` 解析；两边都没传 = 不加载技能。技能会**收窄可用工具**并把技能指令插进系统提示，见 [`SKILL.md`](SKILL.md)。未知技能名 → SSE `error`（`SKILL_NOT_FOUND`），**不会静默退化成"没有技能"** |

**响应 `200 text/event-stream`**

⭐ 流式响应**没有单一 JSON 响应体**：body 是一串事件，每条形如 `data: {...}\n\n`（空行结尾）。下表是 `type` 的全部取值：

| `type` | 载荷示例 | 说明 |
|---|---|---|
| `title` | `{"type":"title","conversation_id":93,"title":"检查点是什么"}` | ⭐ 对话被自动改名时推一次（流的第一帧） |
| `thought` | `{"type":"thought","conversation_id":93,"step":1,"text":"用户问笔记内容，需要检索笔记。"}` | **v3.27 新增**：决策层每一步的"为什么。 `step` 从 1 开始，`text` ≤200 字；**过程事件**，前端渲染在过程区，**不要拼进正文** |
| `stage` | `{"type":"stage","stage":"retrieval","message":"资料检索暂时不可用，本次直接由模型回答"}` | 降级/进度提示，可多次。⚠️ **当前只有一个取值**：检索链路抛异常才推一次（"复习进度"之类的阶段文案还没接） |
| `sources` | 见下方「`sources` 事件」 | RAG 召回的参考资料，**有命中才推一次**，位置在第一个 `delta` 之前 |
| `delta` | `{"type":"delta","conversation_id":93,"text":"检查点"}` | **增量**文本，可多次；前端累加，不是替换。⚠️ v3.27 起正文由"收工时单独一次流式调用"产生，所以 delta 数量多、单条短 |
| `quiz` | `{"type":"quiz","conversation_id":93,"items":[{"id":12,"stem":"…","options":["…"]}]}` | **v3.34 新增**：AI 出题卡片；`items` 里没有 `answer_index`（防泄题），前端渲染成可直接作答的卡片 |
| `pending_approval` | `{"action":"save_plan","week_start":"2026-11-30","question":"…","draft":{…},"thread_id":"8e8822c2369b3a5549229211dd92a123","type":"pending_approval"}` | **v3.25 新增**：模型要写库（存/删计划、写笔记）时图中断，推一次后这条流就结束（不再有正文）。`thread_id` 是 UUID hex，前端原样回传 |
| `error` | `{"type":"error","conversation_id":93,"code":"DB_UNAVAILABLE","message":"本轮回答失败，请重试。"}` | **2026-12-01 新增**：服务层整轮兜底（setup / prepass / 图执行任一失败）。有半截正文时前端保留正文、追加失败标记；`code` 可能是业务错误码或异常类名 |
| `skill` | `{"type":"skill","conversation_id":93,"name":"study-plan","description":"排学习计划…"}` | **2026-12-08 新增**：这一轮加载了技能，**比任何正文都早**推一次。前端据此在消息上标技能；`chat` 与 `resume` 两条流都会推（`resume` 从 checkpoint 的 `state.skill` 读）。没加载技能就**不推**这个事件 |
| `end` | `{"type":"end"}` | 流结束，前端收到后关闭连接 |

⭐ **典型事件顺序（v3.27，一次"查资料"的提问）**：

```
thought(step=1) → sources → thought(step=2) → delta × N → end
```

> 2026-12-08 补：如果本轮加载了技能，`skill` 事件排在**最前面**（`skill → thought → …`）。

说明：`thought` 是过程（决策理由），`delta` 是结果（正文）；两者**不能混** —— 把 `thought` 拼进正文会让用户看到"我先查一下"这类过程话术。

⚠️ **`ping` / `error`（2026-12-01 更新）**：
- `ping`：`fastapi.sse.EventSourceResponse` 只是 `text/event-stream` 的 `StreamingResponse`，**不发心跳**。就算以后加了，也是 SSE 注释行（`: ping`），不是 `{"type":"ping"}` 事件 —— 前端 `streamSSE` 只认 `data:` 开头，收到注释会直接跳过。
- `error`：**chat 和 resume 两条流都会推**（`chat_stream` / `resume_stream` 的整轮 wrapper）。建流前的失败（401 / 无效 `conversation_id` / 请求体不合法）仍走 §0 的 JSON 错误响应；**流开始之后**的异常会变成 `error` 事件再正常结束，不再直接断流。
- 前端仍要两条腿走路：`error` 事件 + 「fetch 抛异常 / 流意外结束」都当失败处理。

⚠️ **`reasoning` 已下线（v3.26）**：生成模型换成 `deepseek-v4.1-flash-1017` 后不再返回 `reasoning_content`，这条事件不再推送。

**完整报文示例**

```
data: {"type":"title","conversation_id":93,"title":"检查点是什么"}

data: {"type":"sources","items":[{"chunk_id":1024,"cite":1,"source_name":"12.子图.md","heading":"子图","score":0.78,"content":"子图是把一组节点打包成一个节点…","backfilled":false}]}

data: {"type":"delta","conversation_id":93,"text":"检查点"}
data: {"type":"delta","conversation_id":93,"text":"是 LangGraph 用来保存对话状态的。"}

data: {"type":"end"}
```

**要写库时的结尾（确认卡）**

```
data: {"type":"delta","conversation_id":93,"text":"我把下周排好了，"}

data: {"type":"pending_approval","action":"save_plan","week_start":"2026-11-30","question":"确认保存「2026-11-30」这一周的计划吗？同一周会覆盖旧版。","draft":{"week_start":"2026-11-30","days":[…],"note":"总计 8.2 小时"},"thread_id":"8e8822c2369b3a5549229211dd92a123"}

data: {"type":"end"}
```

⭐ 卡出来之后**这一轮就没有正文了**：模型停在 `interrupt` 上等人回话。前端要弹卡、把 `thread_id` 存下来，
用户点完再走 §4.6.1 的 `resume`。刷新页面则用 `GET /conversations/{id}/pending` 把卡捞回来。

⭐ **检索降级时**，`sources` 的位置会是一条 `stage`（`stage:"retrieval"`），且整轮没有任何 `sources` —— 这不是 bug，
是检索层挂了之后按"无资料直接答"降级。前端别因此显示"0 篇资料"。

**`sources` 事件（v3.14 新增，v3.15 载荷调整，v3.17 加 `backfilled`）**

```json
{
  "type": "sources",
  "items": [
    { "chunk_id": 1024, "cite": 1, "source_name": "12.子图.md", "heading": "子图", "score": 0.78,
      "content": "子图是把一组节点打包成一个节点…", "backfilled": false },
    { "chunk_id": 1031, "cite": 7, "source_name": "12.子图.md", "heading": "子图 > 三、两种用法", "score": 0.0,
      "content": "…", "backfilled": true }
  ]
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `items` | array | 本次回答参考的 chunk，按 `score` 降序；**前 N 条是真召回，后面可能有按节回填块**（最多 6 + 4 条） |
| `items[].chunk_id` | int | `df_document_chunk.id`，前端用作列表 key |
| `items[].cite` | int \| null | **v3.25 补充**：正文里 `[n]` 的编号。**角标与资料的对应关系只认它**，不认数组下标（原因见下方 ⭐） |
| `items[].source_name` | string | 来源文档名，直接展示 |
| `items[].heading` | string | chunk 所属小节标题，**可能为空串** |
| `items[].score` | float | 余弦相似度，两位小数。**回填块恒为 `0.0`**（它们不是检索命中的） |
| `items[].content` | string | **chunk 完整正文**（不截断）。前端在浮层里滚动展示 |
| `items[].backfilled` | bool | **v3.17 新增**：`true` = 这条是为补全上下文追加的「同节兄弟块」，不是检索命中 |

⭐ **前端必须用 `backfilled` 区分这两类**：
- 浮层里回填块显示「同节补充」，**不要显示 `0.00` 分**（会让人以为检索质量差）；
- 气泡上的"已找到 N 篇资料"只数 `backfilled === false` 的，否则会虚报召回量；
- **角标必须按 `cite` 匹配，不能按数组下标**（v3.25 校正）：正文里的 `[n]` 是工具按"本轮第几个命中"编的，agent 模式下并发调工具、回填块插队都会让 `items` 的顺序和编号错位。原来的说法「`[n]` ↔ `items[n-1]` 严格同序」**已作废**——那是检索在进图之前、只有一个来源时的巧合。前端用 `cite` 找到对应条目；老消息没有 `cite` 时才退回"第 n 条"兜底。

⚠️ **两条硬约束**：
1. **不下发 `embedding`** —— 8 KB/条，纯浪费。
2. **没命中就不推** —— 无关问题（如"今天郑州天气"）召回 0 条时**完全不出这个事件**，前端不要写"0 篇资料"的兜底文案，那会显得系统在硬撑。

⚠️ **为什么从 `snippet`（截 120 字）改回完整 `content`（v3.15）**：
- 实测发现 **chunk 正文开头就是它自己的标题**（切分时连标题一起切进去了），120 字里能有 80 字是标题，正文只剩一句 —— 用户点开浮层等于什么都没看到
- 体量根本不是问题：4 条 × 约 600 字 ≈ **2.4 KB**，相比一次生成要推几 KB 正文，这点载荷可以忽略
- 教训：**"顺手截断省流量"这种优化，在没有实测过内容形态之前不要做**

⚠️ 后端只能推**一次**，且必须在第一个 `delta` 之前 —— 否则前端得一边流式写字、一边往上插卡片，布局会跳。

⚠️ **`chunk_id` 当前不能跳转文档详情**：`df_document_chunk` 只存 `source_name`，没有 `document_id` 外键（81 篇是离线脚本直接入库的，不经过 `df_document` 表）。所以第一版前端只展示名字，不做点击跳转；要跳转得先给 chunk 补 `document_id`，属于独立改动。

⭐ **自动改名规则（B 方案）**：处理本请求时，若对话当前 `title` 为空或等于「新对话」，则把它改成**本条消息的前 14 字**，并在流开头推一个 `title` 事件，让前端立刻刷新侧栏。已有自定义标题的对话不会被覆盖。

⚠️ **以后升级为 C 方案（LLM 起名）只改"生成标题"这一处**：把"取前 14 字"换成调小模型总结，事件和接口形状都不变。

⚠️ **流内出错没有 `error` 事件**（v3.25 校正）：建流前的失败走 §0 的 JSON 错误响应；流开始之后抛异常就是直接断流，前端按"流意外结束"兜底。结构化输出（出题等）以后再加 `quiz` 事件，v3 不做。

### 4.9 POST /spaces/{space_id}/documents（旧设计已废弃，路径已按新形状启用）

~~请求 `{ "filename": "LangGraph笔记.md" }` → 响应 `{ "id": 7, ... }`~~

⚠️ **这个设计作废**（2026-11-17）：让服务端凭一个文件名去磁盘上找文件，等于把"文件在哪"变成隐式契约。

~~原因：**资料库按用户隔离，不按空间**；`df_document` / `df_document_chunk` 都只有 `user_id`，没有 `space_id`。~~

⚠️ **上面这条理由已过期（v3.25 更正）**：2026-11-26 空间化之后，`df_document` / `df_document_chunk` **都加了 `space_id`**，
唯一键变成 `(user_id, space_id, source_name)`，检索也只在本空间内做（`services/rag/retrieval.py` 带 `space_id` 过滤）。
"资料跨空间共享"不再是事实，别再按那个前提设计前端。

⭐ **同一个路径已经以另一个形状回来了**：`POST /spaces/{space_id}/documents` 现在是 **multipart 上传**（字段 `file`），见 §4.17 ——
**接这个接口，不要接本节那个 JSON 形状**。用户级的 `POST /documents`（§4.11）仍然保留，落进默认空间「默认空间」。

### 4.10 GET /documents

资料库列表：当前用户已入库的文档及其分块统计。**只读**，数据来自 `df_document`。

**响应 `200 application/json`**

```json
{
  "documents": [
    {
      "id": 254,
      "source_name": "LangGraph/知识点章节/03_State.md",
      "chunk_count": 22,
      "token_count": 5277,
      "updated_at": "2026-11-17T18:47:40+08:00"
    }
  ],
  "summary": { "documents": 81, "chunks": 1428, "tokens": 338637 }
}
```

| 字段 | 说明 |
|---|---|
| `id` | 文档主键，详情接口（§4.12）用它 |
| `source_name` | 文档身份：离线灌库是相对语料目录的路径，上传是文件名 |
| `chunk_count` | 分块数（冗余列，直接读，不 count chunk 表） |
| `token_count` | 该文档所有分块的 token 合计（cl100k 估算，比实际计费高约 9%） |
| `updated_at` | 最近一次入库时间 |
| `summary` | 全库汇总，前端顶部展示用；不给也行，前端能自己加 |

⭐ **列表读 `df_document`，不要 `GROUP BY` chunk 表**：文档表一行一篇，chunk 表只服务检索。
解析失败的文档（如扫描版 PDF）在 chunk 表里根本不存在，文档表能在这种情形下留一行 `status='failed'`——这是当初建它的理由之一。**注意：同步版目前不写这行**（用户当场收到 400 就够了），转异步后才需要。

### 4.11 POST /documents

> ⚠️ **2026-12-08 起改为异步（v3.45）**：上传只"收下"（落盘 + 建 `pending` 行 + 入队），
> 解析 / 切分 / 向量化在后台 worker 里跑，接口**立刻返回 `202`**。
> 下面的同步契约保留作为历史记录；当前行为以本节顶部 + §4.11.1 为准。

**请求 `multipart/form-data`**

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `file` | 文件 | 是 | `.md` / `.markdown` / `.pdf` / `.docx` / `.pptx`，单文件 ≤ 20 MB |

**响应 `202 application/json`**（同步版本是 `201` + 完整统计；现在这时刻还没处理）

```json
{
  "id": 260,
  "source_name": "第 3 讲 状态管理.pptx",
  "chunk_count": 0,
  "token_count": 0,
  "updated_at": "2026-12-08T22:32:05+08:00",
  "status": "pending",
  "error_message": null,
  "progress": null
}
```

| 字段 | 说明 |
|---|---|
| `status` | `pending`（排队）/ `processing`（处理中）/ `done` / `failed` |
| `error_message` | 失败原因，如 `ParseFailed: 解析不出文字，可能是扫描版 PDF` |
| `progress` | **不落库**，处理中才有：`{"stage":"embedding","done":2,"chunks":30}`；重启后归零（任务本身会重新排队） |

**怎么知道处理完没有**：轮询 §4.10 的列表（或 `GET /documents/{id}`），
`status` 变成 `done`/`failed` 就停。前端只在还有 `pending`/`processing` 时轮询（2 秒一次）。

**错误**（都在"收下"这一步，处理阶段的失败进 `status='failed'`，不是 HTTP 错误）

| 场景 | 状态码 | code | 说明 |
|---|---|---|---|
| 没传文件 | 422 | `INVALID_INPUT` | FastAPI 自动拦截 |
| 扩展名不支持 | 400 | `UNSUPPORTED_FORMAT` | `message` 里列出允许的后缀 |
| 超过 20 MB | 413 | `FILE_TOO_LARGE` | |
| ~~解析不出文字~~ | — | — | **不再当场 400**：后台处理时置 `failed` + `error_message`（扫描版 PDF 也是这条路） |

#### 4.11.1 POST /documents/{document_id}/retry（2026-12-08 新增）

把一份 `failed` 的资料重新排队。

- **成功**：`202` + `{"id":…, "status":"pending", …}`（形状同 §4.11 响应）
- **当前不是 failed**：`422 INVALID_INPUT`（"只有处理失败的资料可以重试"）
- **状态已变**（别人刚点过 / 已完成）：`422 INVALID_INPUT`（"状态已变化，请刷新后再试"）

⚠️ 重试依赖**原文件还在服务端**（`uploads/`，由 `(space_id, source_name)` 决定路径）。
处理失败时文件会保留就是为了这个；成功或删除资料时文件会被清理。

⭐ **同名文件是覆盖，不是新增**。`source_name` 取上传的文件名，`(user_id, space_id, source_name)` 是唯一键。
同一个文件在**同一个空间**传两次，第二次替换第一次的 chunk 和文档行——这是幂等，不是 bug。
⚠️ **同名文件正在排队/处理中时再传一次，会直接返回那一行、不再起第二个任务**
（否则同一篇被两个 worker 同时 embedding：既费钱又可能写乱 chunk）。
⚠️ **不同空间可以各存一份同名文件**（空间化之后唯一键才带上 `space_id`）；`/documents` 这条全局路径因为落的是默认空间，同名覆盖也就发生在那一个空间里。

⭐ **`source_name` 必须用 `Path(filename).name` 取最后一段**。客户端可能传 `../../.env` 这种名字，直接拼到磁盘路径上会写到目录外面去。

⭐ **`content_hash` 存的是解析后文本的 sha256**（不是文件字节的 md5）。同一份 PDF 换个阅读器重新导出，字节全变、文本没变，按文件哈希判断会误判成"内容变了"。现在只存不用，将来做增量更新时才读它。

> 📌 **历史：为什么当时先做同步**（2026-11-17 的判断，v3.45 已改异步，保留以便理解取舍）
> 实测 16 KB / 40 分块的 md 全流程 **0.77 秒**（含 4 次 embedding 请求）；20 MB 上限下最坏十几秒。
> 同步的额外好处是响应体里直接带 `chunk_count`，前端不用再查一次。详细决策见 `ARCH.md` ADR-009。
> **当时自己写下的触发条件**："单次处理超过 60 秒就必须转异步"。
> 2026-12-08 转异步的**真实理由不是撞了 60 秒**，而是：① 请求被占住时用户没有任何进度可看；
> ② 失败只能整段重传、重传要重新付一遍 embedding；③ `status` 列早就存在却没被使用，长任务能力是缺口。

#### 4.11.2 同步实现的历史限制（v3.45 已解决，留档）

1. 大 PDF 解析 + 向量化要几十秒，部署在 nginx 后面会撞 60 秒超时 → **已改异步 + 前端轮询**（v3.45）
2. ~~没有 `DELETE /documents/{id}`，传错了只能跑脚本清库~~ → **已补上**（§4.13，2026-11-18）
3. 不做重名确认，直接覆盖
4. **markitdown 对损坏文件不抛异常**：实测把乱写的 `.docx` 解析成 `'this is not a real docx'`（原始字节当文本返回）。这类垃圾会进库变成能检索到的脏数据。正常笔记/课件不受影响，只在文件本身损坏时出现；`load_documents` 的 `skip_errors` 挡不住它（因为没抛异常）


⚠️ 前端 `DocsView` 已经按这个形状写好（`docsApi.list()`），字段不要改。

### 4.12 GET /documents/{id}

单篇详情，**含解析后的完整原文**。列表接口不返回 `raw_text`（模型上是 `deferred=True`，
跟着列表查会把几十 KB 原文全捞出来），所以原文单独取。

**响应 `200 application/json`**

```json
{
  "id": 254,
  "source_name": "简历_苗嘉鑫.pdf",
  "origin_filename": "简历_苗嘉鑫.pdf",
  "chunk_count": 3,
  "token_count": 1200,
  "status": "done",
  "updated_at": "2026-11-17T23:09:33Z",
  "raw_text": "# 苗嘉鑫\n\n..."
}
```

| 字段 | 说明 |
|---|---|
| `id` | 文档主键；**列表接口也要返回它**，否则前端拿不到标识 |
| `raw_text` | 解析后的完整 markdown 原文；早期灌库的行可能为 `null` |
| `status` | 通常 `done`；转异步后会出现 `pending` / `processing` / `failed` |

**错误**

| 场景 | 状态码 | code |
|---|---|---|
| id 不存在，或不属于当前用户 | 404 | `DOCUMENT_NOT_FOUND` |

⭐ **归属检查同 §0.2**：`WHERE` 必须同时带 `id` 和 `user_id`，查不到一律 404，不区分"不存在"和"不是你的"。

⚠️ **`raw_text` 是 deferred 列**：ORM 查询必须显式 `undefer(Document.raw_text)`，
否则异步下访问该属性会抛 `MissingGreenlet`（不是查不到，是根本没查）。

### 4.13 DELETE /documents/{id}

删除一篇文档：**分块和文档行一起删，同一事务**。

**响应 `204 No Content`**（无响应体）

**错误**

| 场景 | 状态码 | code |
|---|---|---|
| id 不存在，或不属于当前用户 | 404 | `DOCUMENT_NOT_FOUND` |

⭐ **两表没有外键，必须手动删**。`df_document_chunk` 与 `df_document` 只靠
`(user_id, source_name)` 逻辑关联，数据库不会级联。**只删文档行会留下孤儿分块**——
占空间，而且向量还在库里，**仍然能被检索命中**（列表里看不到，但问问题时它会作为依据出现）。

删除顺序（同一事务内）：

1. `get_by_id(db, user_id, id)` 拿到整行（同时完成归属校验），拿不到 → 404
2. `document_chunk_repo.delete_by_source(db, user_id, source_name)`
3. 删 `df_document` 行
4. 由调用方 commit

⚠️ **幂等性**：连删两次，第二次返回 404。按 §0.2 的规矩，不区分"不存在"和"不是你的"。

---

### 4.14 记忆（`/memories`，v3.25 补）

> `df_memory` 是**从对话里提炼出来的结论**（不是原文，原文在 `df_message`），三层作用域：
> `global`（跨空间）/ `space`（本空间）/ `session`（本会话）。
> 写入由 Agent 工具做（对话里说"记住我周三晚上没空"），用户侧只做**看 / 改 / 删**——所以这里没有 `POST`。
> 表结构见 §5.11。

#### 4.14.1 GET /memories

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `scope` | string | ❌ | `global` / `space` / `session`；不传 = 三层全给 |
| `space_id` | int | ❌ | 按空间过滤。⚠️ 只作用于 `scope='space'` 的行，`global` / `session` 照常返回 |
| `conversation_id` | int | ❌ | 只在 `scope='session'` 时生效，别的 scope 传了也忽略 |

**响应 `200`**：`MemoryOut` 数组，按 `id` 倒序（新的在前）。

```json
[{"id": 31, "scope": "space", "kind": "preference", "content": "周三晚上不排计划",
   "importance": 4, "space_id": 2, "conversation_id": null,
   "status": "active", "created_at": "2026-11-26T21:00:00+08:00",
   "observed_at": "2026-11-26T21:00:00+08:00"}]
```

| 字段 | 说明 |
|---|---|
| `scope` | `global` / `space` / `session` |
| `kind` | `fact`（事实）/ `preference`（偏好）/ `decision`（决定）/ `episode`（一次经历） |
| `content` | 一句话结论，≤200 字 |
| `importance` | 1~5，注入排序用 |
| `space_id` / `conversation_id` | 作用域锚点，可为 `null` |
| `status` | 只会是 `active`（软删的查不到） |
| `observed_at` | 这条事实什么时候被观察到（和 `created_at` 不同：补记旧事时会更早） |

⚠️ **只返回 `status='active'`**，且**最多 100 条**（`limit` 写死没开放成参数）。记忆攒到 100 条以上就只能靠 `scope` / `space_id` 缩小范围——要分页得先给接口加游标。
⚠️ `space_id` 的过滤是**安全边界**不是便利功能：`scope='space'` 的记忆只属于那个空间，放开就是跨空间泄露。

#### 4.14.2 PATCH /memories/{memory_id}

```json
{"content": "周三晚上和周五上午都不排计划", "importance": 5}
```

| 字段 | 类型 | 约束 |
|---|---|---|
| `content` | string | 1~200 字；服务端会**压缩连续空白**后再存 |
| `importance` | int | 1~5，越界 422 |

**响应 `200`**：更新后的 `MemoryOut`。
⚠️ **不能改作用域**：改层级等于换一条记忆（`global` 变 `space` 是"这句话的适用范围变了"，不是编辑），要那样做就删了重记。
❌ `404 MEMORY_NOT_FOUND`：不存在 / 不是你的 / 已经软删。

#### 4.14.3 DELETE /memories/{memory_id}

**响应 `204`**，无正文。
⭐ **软删**（`status='deleted'`）：记忆是用户资产，误删要能查回来；物理清理由后台任务按策略做。
⚠️ 所以**连删两次，第二次 404** —— 第一次之后它就不在 `active` 集合里了。

---

### 4.15 科目（空间内 `df_subject`，v3.25 补）

> 空间内部的分类：**打卡、计划、统计都按它聚合**。以前"今天页"直接拿**空间名**当科目写库，空间化之后那是错的
> —— 一个空间里可以有好几个科目（如「LangGraph」空间里学科目「中断」「子图」）。
> 表结构见 §5.12。

**`SubjectOut`**

```json
{"id": 7, "name": "LangGraph", "space_id": 2}
```

#### 4.15.1 GET /spaces/{space_id}/subjects

**响应 `200`**：`SubjectOut` 数组。空间不存在/不属于你 → `404 SPACE_NOT_FOUND`。

#### 4.15.2 POST /spaces/{space_id}/subjects

```json
{"name": "MySQL"}
```

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `name` | string | ✅ | 1~30 字；服务端折叠空白后存 |

**响应 `201`**：`SubjectOut`。
⭐ **幂等**：同一空间内同名科目已存在时，**直接返回已有的那条**（`201`，不报 409、不重复插）。所以前端"新建科目"可以放心重试。
⚠️ 唯一约束是 `(user_id, space_id, name)` —— 不同空间允许同名。

#### 4.15.3 DELETE /spaces/{space_id}/subjects/{subject_id}

**响应 `204`**，无正文。**硬删**（科目本身没有历史价值）。
❌ 不存在 / 不属于你 → `404 SUBJECT_NOT_FOUND`。

⚠️ **删科目不改历史打卡**：`df_study_record.subject` 存的是**文本快照**，不是外键。删掉「MySQL」之后，
以前的打卡仍然算在「MySQL」名下（统计不会凭空少一块）—— 这是有意的，否则改一次科目名就把历史数据洗了。
⚠️ 删空间会**级联删科目**（`df_subject.space_id` 有 `ON DELETE CASCADE`），但空间里的打卡/计划不受影响。

---

### 4.16 手写笔记（`POST /spaces/{space_id}/notes`，v3.25 补）

> 用户直接在界面里写一篇 markdown 笔记，走**和上传同一条入库链**（切分 → 向量化 → 落 `df_document` + `df_document_chunk`），
> 所以写完立刻能被检索到。**同步执行**，请求会阻塞到入库完成（和 §4.11 一样）。

**请求 `application/json`**

```json
{"title": "B+ 树索引复习", "content": "# B+ 树\n\n所有数据都在叶子节点…"}
```

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `title` | string | ✅ | 1~80 字 |
| `content` | string | ✅ | 1~200000 字（markdown 原文，不渲染直接入库） |

**响应 `201 application/json`**：`DocumentOut`（同 §4.10 列表项，前端可直接插进资料列表）。

⭐ **`source_name = 标题.md`，同标题再写一次是覆盖**（幂等），不是再存一版。
用户心智是"我改的是这篇笔记"，不是"又多了第 10 版"；要留旧版得靠版本控制，不是靠多传几次。
⚠️ 标题/正文去空白后为空 → `400 PARSE_FAILED`（不是 422：schema 的 `min_length` 拦不住纯空格）。
⚠️ 空间不存在/不属于你 → `404 SPACE_NOT_FOUND`（写之前先校验，和 §4.6 一个道理）。

---

### 4.17 空间内的资料（`/spaces/{id}/documents`，v3.25 补）

> §4.10 / §4.11 是**用户级**的资料接口；这两个是**空间版**，形状完全一样，只是多一层空间归属（先校验空间，再查/写）。
> ⚠️ 与 §4.9 区分：§4.9 作废的是那个 `{filename}` JSON 形状，**不是"按空间分区"这件事** —— 现在资料确实带 `space_id`，检索也只在本空间内做。

| 接口 | 说明 |
|---|---|
| `GET /spaces/{space_id}/documents` | 响应同 §4.10 的 `DocumentListOut`，只列这个空间的文档 |
| `POST /spaces/{space_id}/documents` | `multipart/form-data`，字段/限制/错误码同 §4.11；**响应 `202 DocumentOut`（`status=pending`，2026-12-08 起异步）** |

⚠️ 两者都先校验空间归属，查不到 → `404 SPACE_NOT_FOUND`（不是空列表：空列表会让"空间不是你的"看起来像"这个空间没资料"）。
⭐ 前端 `docsApi.list(spaceId)` / `docsApi.upload(file, spaceId)` 传了空间就走这两个接口，不传走 §4.10 / §4.11 的全局接口。

---

### 4.18 运维指标（`GET /admin/metrics`，v3.25 补）

> 把 `df_trace` 里的检索日志（`kind='rag'`）聚合成一屏能看懂的指标。**只读**、不写库、不调模型。
> 定位是"我自己看检索有没有变差"，不是产品功能。

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `hours` | int | ❌ | 统计窗口（小时），默认 `24`，范围 `1~720`（30 天）；越界 422 |

**响应 `200 application/json`**

```json
{
  "window_hours": 24,
  "total_requests": 137,
  "latency_ms": {"p50": 210.5, "p95": 640.0, "p99": 980.0, "max": 1620},
  "status": {"ok": 120, "empty": 12, "degraded": 5},
  "rates": {"degraded": 0.0365, "zero_recall": 0.0876},
  "context": {"avg_chunks": 5.24, "avg_backfilled": 1.1, "backfill_rate": 0.62},
  "health": ["零召回率 8.8% —— 这是「知识库缺内容」，不是故障"]
}
```

| 字段 | 说明 |
|---|---|
| `status` | 三态分布：`ok` 正常 / `empty` 没召回 / `degraded` 检索挂了 |
| `rates.degraded` | **真故障**占比，>5% 要查 LLM / 数据库连接 |
| `rates.zero_recall` | **不是故障**：知识库缺内容。>30% 说明该补资料或换问法 |
| `context.avg_chunks` | 模型这一轮实际看到的 chunk 数（含回填），长期 >12 要查 `RAG_SECTION_EXPAND_WINDOW` |
| `health` | 人话结论数组，**空数组 = 一切正常**；每条都带具体数字 |

⭐⭐ **`N/A ≠ 0`**：窗口内没有请求时，分位数是 `null` 而不是 `0`（"没有请求"和"平均耗时 0ms"是两件事）。前端渲染成 `—`，别显示 `0.0`。
⚠️ **没有独立的 admin 权限体系**：`user_id` 来自 token，**每个人只能看到自己的指标**。真上多租户要先加权限校验，否则谁都能看别人的调用量。
⚠️ 这个接口**不因为数据难看而报错**（阈值只是给 `health` 加结论），只有真连不上库才会 5xx —— 否则"出问题时连指标都看不到"。

#### 4.18.1 工具调用指标（`GET /admin/metrics/tools`，v3.37 补）

> 把 `df_trace` 里的工具日志（`kind='tool'`）聚合成一屏：调了多少次、失败多少、P95 多慢、哪个工具最慢。
> **只读**、不写库、不调模型。和检索指标分开算 —— 检索是"每轮固定一次"，工具是"模型自己决定几次"，混在一起算比率没有意义。

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `hours` | int | ❌ | 统计窗口（小时），默认 `24`，范围 `1~720`；越界 422 |

**响应 `200 application/json`**

```json
{
  "window_hours": 168,
  "total_calls": 137,
  "latency_ms": {"p50": 120.0, "p95": 640.0, "p99": 980.0, "max": 1620},
  "status": {"ok": 128, "empty": 4, "degraded": 3, "denied": 2},
  "rates": {"degraded": 0.0219, "denied": 0.0146},
  "result_chars": {"avg": 1200.0, "max": 4800},
  "by_tool": [
    {"tool": "search_notes", "total": 80, "ok": 76, "empty": 3, "degraded": 1,
     "denied": 0, "p50": 300.0, "p95": 900.0, "avg_result_chars": 3400.0}
  ],
  "health": []
}
```

| 字段 | 说明 |
|---|---|
| `status` | 四态：`ok` / `empty` / `degraded`（工具报错）/ `denied`（**用户取消，不是故障**） |
| `rates.degraded` | 真失败占比，>5% 进 `health` |
| `rates.denied` | 用户在确认卡上取消/拒绝的占比；**不判成故障** |
| `result_chars.avg` | 工具平均返回字数；>5000 会提示"接近上下文预算" |
| `by_tool` | 按工具名分组（最多 20 个），含 P50/P95 与平均返回字数 |
| `health` | 人话结论，**空数组 = 正常**；P95 很小时不报"长尾倍率"（避免 39077 倍这种荒谬判词） |

⚠️ `N/A ≠ 0`：窗口内没有调用时，`latency_ms` 的分位数是 `null`，不是 `0`。
⚠️ 和 §4.18 一样：只按 token 里的 `user_id` 过滤，**每个人只能看到自己的工具调用**。

### 4.19 技能目录（`GET /skills`，2026-12-08 新增）

技能是**随代码分发的静态资产**（`skills/<名字>/SKILL.md`），不含用户数据，所以这个接口不需要鉴权也不分租户。

**响应 `200 application/json`**

```json
{
  "items": [{ "name": "study-plan", "description": "排学习计划（按天，1~31 天）…", "version": "0.1.0" }],
  "errors": { "broken-skill": "frontmatter 缺 description" }
}
```

| 字段 | 说明 |
|---|---|
| `items` | 可用技能：名字 / 描述 / 版本。**不含正文**（正文只在加载时进模型上下文） |
| `errors` | 加载失败的技能及原因。`items` 里有、`errors` 里没有 = 健康；两边都空 = 这个部署没装技能 |

⚠️ 前端用它渲染输入框的 `/` 菜单；**正文永不出口**，避免把提示词当接口数据。

---

## 5. 数据模型

### 5.1 df_study_record

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | 索引 `(user_id, date)`、`(user_id, space_id)` |
| `space_id` | bigint | **v3.25 补充**：所属空间（记忆边界）。无外键；不传时落默认空间「默认空间」（旧库名「未分类」兼容） |
| `date` | date | 打卡日期 |
| `subject` | varchar(50) | **科目名**（对齐 `df_subject.name`，但**不是外键**：存文本快照，见 §4.15） |
| `duration_minutes` | int | 1~1440 |
| `mood` | varchar(10) | 可空 |
| `note` | text | 可空 |
| `created_at` | timestamptz | 默认 `now()` |

### 5.2 df_study_plan

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | |
| `space_id` | bigint | **v3.25 补充**：所属空间；部分唯一索引 `(user_id, space_id, week_start) where status='approved'` |
| `week_start` | date | 计划起始周。⚠️ 唯一键是 `(user_id, space_id, week_start)`，**不是** 只有 `(user_id, week_start)` |
| `days` | jsonb | 计划正文 |
| `note` | text | 汇总说明 |
| `status` | varchar(20) | `approved` / `superseded`（`draft` 预留，当前不写） |
| `thread_id` | varchar(80) | `= df_conversation.thread_id`（UUID hex，2026-12-01 起）：计划在哪次对话里生成（ADR-007：一个对话一个 thread，不做"计划独立 thread"） |
| `created_at` | timestamptz | 默认 `now()` |

⭐ 每次 approve：旧计划 `approved → superseded`，新记录**直接以 `approved` 落库**，同一事务内完成；靠部分唯一索引 `(user_id, space_id, week_start) where status='approved'` 兜底"一个用户在同一空间里一周只有一份生效计划"。

⚠️ **草案不落表（v3.20，见 `docs/AGENT.md` §7）**：`status='draft'` 是留给以后「草稿箱」的枚举值，**本期不写**。生成阶段的草案只活在会话 checkpoint 里 —— 用户连改 3 轮就写 3 行 `draft` 是脏数据，且与 ADR-007「checkpoint 是执行真相」冲突。

### 5.3 df_space

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | 组合唯一 `(user_id, name)` |
| `name` | varchar(12) | 空间名 |
| `created_at` | timestamptz | 默认 `now()` |

### 5.4 df_conversation

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `space_id` | bigint FK → `df_space` | `ON DELETE CASCADE` |
| `title` | varchar(30) | 首条消息前 14 字 |
| `created_at` | timestamptz | 索引 `(space_id, created_at)` |

### 5.5 df_message

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `conversation_id` | bigint FK → `df_conversation` | `ON DELETE CASCADE` |
| `role` | varchar(10) | `auth.py` / `assistant` |
| `kind` | varchar(10) | `chat`（聊天）/ `tool`（工具），默认 `chat` |
| `interrupted` | boolean | 是否被用户中断，默认 `false` |
| `content` | text | 消息正文 |
| `sources` | jsonb | **v3.16 新增**：这条回复引用的 chunk 明细（同 §4.8 `sources` 事件的结构）；`null` = 用户消息或无召回 |
| `created_at` | timestamptz | 索引 `(conversation_id, id)` |

### 5.6 df_trace（评估体系留口子）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | 索引 `(user_id, created_at)` |
| `conversation_id` | bigint | 可空。**v3.45 新增**：关联对话；索引 `(user_id, conversation_id, created_at)`。Agent 评测按它把工具调用串回会话，旧记录为空 |
| `kind` | varchar(20) | `rag`（检索）/ `tool`（工具调用）/ `chat`（整轮对话） |
| `query` | text | 可空，检索词或用户输入 |
| `payload` | jsonb | 结构化明细：召回 chunk + 分数 / 工具名 + 参数 + 返回 / token 数 |
| `latency_ms` | int | 可空，本段耗时 |
| `created_at` | timestamptz | 默认 `now()` |

⭐ **先写后读**——一开始只攒数据；现在运维看板读 `kind='rag'` / `kind='tool'` 做聚合，
`eval/agent/` 也按 `conversation_id` 读工具调用做 Agent 评测。

### 5.8 df_document_chunk（RAG 语料表，2026-11-14 新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | 资料按用户隔离；索引 `(user_id, source_name)` |
| `space_id` | bigint | **v3.25 补充**：所属空间；索引 `(user_id, space_id, source_name)`。同名 chunk 可以存在于不同空间 |
| `source_name` | varchar(255) | 来源文档名，如 `12.子图.md` |
| `chunk_index` | int | 该 chunk 在原文档中的序号（从 1 开始） |
| `heading` | varchar | **v3.25 补充**：chunk 的小节标题（可空）。§4.8 `sources.items[].heading` 就是它 |
| `content` | text | chunk 文本（切分后的一段，几百字） |
| `embedding` | **vector(1024)** | DashScope embedding 生成的向量（依赖 pgvector 扩展）；换模型必须全库重灌 |
| `token_count` | int | 可空，本段 token 数 |
| `created_at` | timestamptz | 默认 `now()` |

⭐ **一行 = 一个 chunk**：文档入库前按段落切分，每段单独 embedding。检索管道（chat 时相似度召回 top-k）尚未实现——见 §6 路线图第 7 步。

### 5.7 LangGraph 侧

| 项 | 说明 |
|---|---|
| 检查点 | `PostgresSaver`，表由它自建（`checkpoints` 等），不手改 |
| 偏好 | `PostgresStore`，`namespace = ("preferences", user_id)` |

⭐ 全部用同一个 PG 库（`E:\pg` 环境），业务表加 `df_` 前缀区分。

### 5.9 df_document（知识库文档，2026-11-17 新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | 所属用户 |
| `space_id` | bigint | **v3.25 补充**：所属空间；**唯一键 `(user_id, space_id, source_name)`** |
| `source_name` | varchar(255) | 文档身份；**唯一键 `(user_id, space_id, source_name)`** |
| `origin_filename` | varchar(255) | 用户看到的原始文件名，可空 |
| `status` | varchar(20) | `pending` / `processing` / `done` / `failed`，默认 `done` |
| `error_message` | text | 失败原因（如"扫描版 PDF 无可提取文字"），可空 |
| `chunk_count` | int | 冗余，列表页直接读，默认 0 |
| `token_count` | int | 冗余，默认 0 |
| `content_hash` | varchar(64) | 解析后文本的 sha256（不是文件字节的 md5）；只存不用，将来做增量更新才读 |
| `created_at` | timestamptz | 默认 `now()` |
| `updated_at` | timestamptz | 重灌时刷新 |

索引：`(user_id, space_id, source_name)` 唯一（v3.25 更正，原为 `(user_id, source_name)`）、`(user_id, space_id)` 复合、`(user_id, status)` 复合。

⭐ **为什么不从 chunk 表反推文档列表**：

1. **失败的文档在 chunk 表里不存在**——扫描版 PDF 转不出文字，0 个 chunk，反推会让它在列表里直接消失，用户传了文件却说没传
2. **列表是高频读**：一行一篇，比每次 `GROUP BY` 1428 行便宜得多
3. **文档级属性无处安放**：状态、原文件名、内容哈希、切分版本，都不是任何单个 chunk 的属性

⭐ **两表必须在同一事务里写**：`ingest_document` 的顺序是「删旧 chunk → 插新 chunk → upsert 文档行」，一个事务。否则中断会留下"列表里有这篇、检索里没有"的半截状态。

---

### 5.10 df_user（账号表，v3.18 新增）

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | `bigserial` | PK | **就是业务表里的 `user_id`**，不另设映射 |
| `username` | `varchar(32)` | unique + index | 登录名，1~32 字；必须有唯一约束，否则能注册出两个同名账号 |
| `password_hash` | `varchar(255)` | not null | 格式 `盐hex:哈希hex`，scrypt 派生；**不可逆**，不能改成明文 |
| `is_active` | `boolean` | not null, default `true` | 停用后登录直接拒（**已签发的 token 到期前仍然有效** —— JWT 无状态的老问题） |
| `created_at` | `timestamptz` | not null, default `now()` | |

⚠️ **不加外键**：与现有 7 张业务表保持一致（ADR-004 定的"靠 `user_id` 逻辑关联"）。好处是删用户不用级联，坏处是没有数据库兜底 —— 隔离完全靠代码里每条 `WHERE` 都带 `user_id`。

⚠️ **账号从哪来**：`POST /auth/register`（§7.1.1，受 `ALLOW_SIGNUP` 开关控制）；改密码用 `scripts/set_password.py`。
`id=1` 是历史数据所有者（82 篇笔记 / 3 个空间 / 656 条 trace），不动它。

---

### 5.11 df_memory（Agent 记忆，2026-11-26 新增）

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | `bigserial` | PK | |
| `user_id` | bigint | 索引 `(user_id, scope, space_id)` | |
| `scope` | varchar(10) | | `global` / `space` / `session`（三层作用域） |
| `space_id` | bigint | 可空 | `scope='space'` 时必填；`global` / `session` 为空 |
| `conversation_id` | bigint | 可空 | `scope='session'` 时必填 |
| `kind` | varchar(16) | | `fact` / `preference` / `decision` / `episode` |
| `content` | text | | 一句话结论（**不是原文**，原文在 `df_message`） |
| `embedding` | `vector(1024)` | 可空 | 写入时做冲突判定的向量（同作用域相似度 ≥0.92 视为同一条，走更新而非新增）；**注入侧还没用向量召回** |
| `source_refs` | jsonb | 默认 `[]` | 来源：`message_id` / `tool_trace_id` / `document_id` 列表 |
| `confidence` | float | 默认 `0.8` | 置信度 0~1 |
| `importance` | int | 默认 `3` | 1~5，注入排序用 |
| `status` | varchar(12) | 默认 `active` | `active` / `superseded` / `deleted`（**不做 candidate**：即时生效，用户可删） |
| `supersedes_id` | bigint | 可空 | 被这条替代的旧记忆 id（版本链，**不覆盖历史**） |
| `observed_at` | timestamptz | 默认 `now()` | 这条事实什么时候被观察到 |
| `valid_from` / `valid_to` | timestamptz | 可空 | 事实的生效区间；`valid_to` 为空 = 仍有效 |
| `created_at` / `updated_at` | timestamptz | 默认 `now()` | |

⭐⭐ **和另外三张表别混**（这是最容易理解错的一处）：

| 存什么 | 在哪 |
|---|---|
| 会话原文（照原样，不提炼） | `df_message` + LangGraph checkpoint |
| 空间里的资料原文（RAG 检索） | `df_document_chunk` |
| **提炼后的一句话结论（跨会话复用）** | **`df_memory`** |

⭐ **注入侧现在是"按作用域各取最近几条"，不是向量召回**（v3.25 据 `services/memory/inject.py` 校正）：每轮对话取 global ≤5 条 / space ≤8 条 / session ≤3 条，
再按字符预算（300 / 800 / 300）拼成一段塞进 system prompt。embedding 目前的用途是**写入时判重**（同作用域相似度 ≥ `0.92` 当同一条，走更新）。
将来改成"先按 scope/space 过滤再算相似度"时，**别退化成先全库搜再过滤** —— 过滤必须在相似度之前，否则近似索引会把该看到的行挤掉。
⚠️ `space` 层记忆是**空间隔离**的一部分：把别的空间的记忆注入进来等于跨空间串味，比检索结果串味更严重（它是"结论"不是"资料"）。

### 5.12 df_subject（空间内科目，2026-11-26 新增）

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | `bigserial` | PK | |
| `user_id` | bigint | 索引 `(user_id, space_id)` | |
| `space_id` | bigint | FK → `df_space`，`ON DELETE CASCADE` | 删空间级联删科目 |
| `name` | varchar(30) | 唯一 `(user_id, space_id, name)` | 科目名，如 `LangGraph` / `MySQL` / `复盘` |
| `created_at` | timestamptz | 默认 `now()` | |

⭐ **为什么要这张表**（而不是继续用自由文本）：打卡、计划、统计都按 `subject` 聚合，自由文本会出现「LangGraph / langgraph / LangGraph 中断」三个名字各算一份，统计直接失真。
⚠️ 它是**分类字典**，不是打卡的外键：`df_study_record.subject` 仍是文本快照（删科目不改历史，见 §4.15）。

### 5.13 df_user_setting（用户设置，2026-11-26 新增）

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `user_id` | bigint | PK（1:1 用户） | |
| `llm_api_key` | text | 可空 | **Fernet 密文**（密钥由 `JWT_SECRET` 派生）；接口只回掩码 |
| `llm_base_url` | varchar(255) | 可空 | 自定义 OpenAI 兼容地址 |
| `llm_model` | varchar(80) | 可空 | 自定义模型名 |
| `enabled_models` | jsonb | 默认 `[]` | 勾选启用的模型 id（去重保序） |
| `model_group` | varchar(40) | 可空 | 模型分组标签，如「阿里」 |
| `updated_at` | timestamptz | 默认 `now()` | |

⚠️ **为什么不塞进 `df_user`**：设置会继续长（主题、默认空间、导出偏好…），塞进账号表会让每次鉴权查询都拖着这些列；而且 Key 要加密、和口令哈希是两套处理，混在一张表容易被一把 `select` 带走。

---

## 6. 建议实现顺序

| 步 | 做什么 | 为什么这个顺序 |
|---|---|---|
| 1 | 骨架 + `/health`（lifespan、错误中间件） | 让服务先跑起来 |
| 2 | models + Alembic：`df_space` / `df_conversation` / `df_message` / `df_study_record` | 表是后面一切的地基 |
| 3 | 空间 CRUD（§4.1~4.3） | 最简单的增删查，用来把分层跑顺 |
| 4 | 对话列表与消息存取（§4.4~4.6） | 把前端的 localStorage 搬进库 |
| 5 | `POST /checkins` + `GET /checkins?days=364` | 主页计时结束上报 + 52 周热力图 |
| 6 | `POST /conversations/{id}/messages` SSE 接 LangGraph | 第一个真正调模型的接口 |
| 7 | plans SSE（§2） | 最复杂，放最后 |


### 6.1 状态与后续路线（2026-11-17 更新）

**已完成**：步骤 1~7 全部落地（含 §4.7 删除对话）；前端 Vue3 已接全部接口；容器化部署（compose 双容器 + 命名卷）；`df_document_chunk` + `df_document` 表已建。

第 7 步实测结果：**81 篇 / 1428 分块 / 309,780 token / 34 秒**（143 个 embedding 请求，批量上限 10 条）；检索 top-1 命中验证通过；同一篇重复入库不产生重复行（幂等）。

**2026-11-17 追加**：离线路径之外补了用户级网页上传 `POST /documents`（§4.11，同步版）和文档表 `df_document`（§5.9）；原 §4.9 的"资料挂在空间下"设计作废。

同日完成的上传实测：`.txt` → 400 `UNSUPPORTED_FORMAT`；21 MB → 413 `FILE_TOO_LARGE`；16 KB md → 201 且 0.77 秒；同名传两次 → `chunk_count` 不翻倍（幂等）。

**2026-11-18**：补 `GET /documents/{id}`（§4.12）与 `DELETE /documents/{id}`（§4.13）；列表补 `id` 字段。

**同日 RAG 检索接入**：聊天前先检索 top-4（阈值 0.5），命中内容拼进 system prompt。**§4.8 的 SSE 契约完全不变**——检索对前端透明，仍是 `title` / `delta` / `end` / `error` 四种事件。召回明细写 `df_trace`（`kind='rag'`，payload 只存 chunk_id + 来源 + 分数，不存正文）。
前端资料库重做：markdown 渲染（marked + DOMPurify，防用户上传内容里的 XSS）、独立阅读视图取代弹窗、搜索、行内删除。

**后续路线**：

| 步 | 做什么 | 产出 | 状态 |
|---|---|---|---|
| 7 | **RAG 入库管道**：读笔记 → 切 chunk → 调 embedding → 批量写入 §5.8 | 知识库数据 | ✅ 2026-11-17 |
| 8 | **检索节点**：提问向量 → top-k chunk → 注入 chat prompt（契约不变，对前端透明） | chat 带 RAG | ✅ 2026-11-18 |
| 9 | **trace 落库**：检索 chunk+分数（`kind=rag`）/ 工具调用（`kind=tool`）写入 §5.6 | 评估数据 | ✅ 2026-11-18 |
| 10 | **评估体系**：20~30 个问答对标注 → 召回率 / 工具调用准确率 | 学长说的必问点①②闭环 | ✅ 2026-11-18（36 条 / Recall@4 93.5%） |
| 11 | **引用来源展示**：SSE 加 `sources` 事件 + 气泡下渲染参考资料 | RAG 在界面上可见 | ← 下一个 |
| 12 | 阶段 2 四件套：Redis / pytest / 幂等 / 日志 | 工程能力 | 未开始（12 月） |

⚠️ 第 8、9 步要一起做：检索完顺手把 `{chunk_id, score}` 写进 `df_trace`，分两次做等于把那段代码改两遍。

⚠️ **已知技术债**：`ingest_document` 目前自己 `SessionLocal()`，不接 `db` 参数。接网页上传时必须改成注入——上传要做"写 chunk + 改 `df_document.status`"两件事，必须同一事务；现在这个结构做不到跨表原子。


---

## 7. 鉴权（v3.18 新增）

> ⚠️ **这一节改变了所有接口的调用方式。** v3.18 起，除登录接口外全部接口都必须带
> `Authorization: Bearer <token>`；`X-User-Id` 头已废弃（过渡安排见 §7.3）。

### 7.1 POST /auth/login

**请求**

```http
POST /api/v1/auth/login
Content-Type: application/json

{"username": "demo_user", "password": "<your-password>"}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `username` | string | ✅ | 登录名，1~32 字 |
| `password` | string | ✅ | 明文密码（生产必须走 HTTPS，否则等于裸奔） |

**响应 200**

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIi...",
  "token_type": "bearer",
  "expires_in": 7200,
  "user": {"id": 1, "username": "demo_user"}
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `access_token` | string | JWT；前端存下来，之后每个请求放进 `Authorization` 头 |
| `token_type` | string | 恒为 `"bearer"`；拼头时用 `Bearer <token>`（大小写不敏感，习惯写 `Bearer`） |
| `expires_in` | int | 有效期秒数，默认 7200（= 120 分钟）；前端据此提前静默续期 |
| `user` | object | 当前账号，省一次查库 |

**错误**

| HTTP | code | 触发 |
|---|---|---|
| 401 | `INVALID_CREDENTIALS` | 用户名不存在 / 密码错 / 账号被停用 —— **三者文案完全一致，不区分** |
| 422 | `INVALID_INPUT` | `username` 或 `password` 缺失 / 类型错 |

```json
{"error": {"code": "INVALID_CREDENTIALS", "message": "用户名或密码错误", "request_id": "req_8f3a"}}
```

⚠️ **三条实现约束**（原理见 ARCH §12.3）：
1. "用户不存在"**也要**跑一次假哈希，响应时间与"密码错"一致（Python 3.12 实测约 137 ms）
2. 三种失败路径返回**同一句** `message`，不给攻击者区分依据
3. 不返回"账号已停用"之类的细分提示

### 7.1.1 POST /auth/register（v3.19 新增）

**需要服务端开关打开**：`ALLOW_SIGNUP=true`（默认 `false`）。

**请求**

```http
POST /api/v1/auth/register
Content-Type: application/json

{"username": "tester", "password": "tester123"}
```

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `username` | string | ✅ | 1~32 字，全局唯一（对齐 `df_user.username varchar(32)`） |
| `password` | string | ✅ | **8~128 字**（登录不卡下限，避免老账号被卡住） |

**响应 `201`** —— 和 §7.1 **完全同一形状**（注册即登录，省一次往返）

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "token_type": "bearer",
  "expires_in": 7200,
  "user": {"id": 2, "username": "tester"}
}
```

**错误**

| HTTP | code | 触发 | 前端该显示 |
|---|---|---|---|
| 403 | `FORBIDDEN` | 注册开关关闭 | "注册已关闭"（后端原文） |
| 409 | `USERNAME_EXISTS` | 用户名已被占用（主动查重） | "用户名已存在" |
| 409 | `CONFLICT` | 同名并发注册，撞数据库唯一约束（兜底路径） | 同上一句话处理即可 |
| 422 | `INVALID_INPUT` | 用户名/密码不合规（密码 < 8 位等） | "密码至少 8 位" |

⚠️ **两种 409 来源不同但语义相同**：
- `USERNAME_EXISTS` = 业务层主动查出重名
- `CONFLICT` = 两个同名请求同时通过查重，后到的被数据库唯一约束挡下

对前端是同一件事（用户名不可用），**统一按"用户名已存在"处理**。

⚠️ **为什么注册默认关闭**：单租户自用阶段，多一个公开写入口没有收益，只有被人刷账号的成本。
它不是数据泄露入口（注册者只能看到自己的数据），是**资源滥用**入口 —— 打开时要先想限流。

### 7.2 用 token 调其它接口

```http
GET /api/v1/spaces
Authorization: Bearer eyJhbGciOiJIUzI1NiIs...
```

**401 的两种 `code`，前端必须分开处理**

| HTTP | code | 场景 | 前端动作 |
|---|---|---|---|
| 401 | `UNAUTHORIZED` | 没带 `Authorization` 头 / 验签失败 / token 过期 | **清 token → 跳登录页** |
| 401 | `INVALID_CREDENTIALS` | 只有登录接口会返回 | 原地红字提示，不跳转 |
| 403 | `FORBIDDEN` | 身份有效但操作被禁（预留） | 提示无权限 |

⚠️ **只认 `error.code`，不要靠 `error.message` 文案判断** —— 文案会改，码不会。

⚠️ **SSE 接口（§4.8）同样适用**：token 校验必须在**建流之前**完成，失败直接返回 401 JSON（此时还没有流）。不能先推一帧 `delta` 再报错 —— 流已经开始，状态码改不了了（见 ARCH §6）。

**token 存哪**：`localStorage`。代价是 XSS 能偷走（所以 markdown 渲染必须过 DOMPurify，见 ARCH ADR-010）；`httpOnly` cookie 更安全但要额外配 CSRF。**本项目选 `localStorage`，记录在案。**

### 7.3 过渡期（`X-User-Id` → `Authorization`）—— **已完成，回退已删除**

⚠️ `X-User-Id` 已彻底废除。`get_current_user_id` **只认 `Authorization: Bearer`**，
读不到就是 401 `UNAUTHORIZED`，没有任何回退分支。

| 阶段 | 实际行为 | 状态 |
|---|---|---|
| v3.17 及以前 | 只认 `X-User-Id` | 历史 |
| v3.18 | `Authorization` 优先，`X-User-Id` 回退（临时窗口） | 已结束 |
| **v3.19 起（当前）** | **只认 `Authorization`**；`X-User-Id: 1` 现在会得到 401 | ✅ |

能删干净的原因：前端、`audit_answers.py` 已改成 Bearer；`check_retrieval.py` / `ragas_eval.py` / 入库脚本都直连数据库，本来就不经过 HTTP。

⚠️ 删掉的这个分支等于后门（任何人填 `X-User-Id: 1` 就是 1 号用户），**验证方式**：同一个请求
`GET /spaces` 带 `X-User-Id: 1` 不带 token —— 改之前 200，现在 **401**。这条断言写进了回归测试。

### 7.4 不需要鉴权的接口

| 接口 | 说明 |
|---|---|
| `POST /auth/login` | 当然 |
| `POST /auth/register` | **v3.25 补充**：注册本来就发生在登录前，不可能已经有 token；受 `ALLOW_SIGNUP` 开关控制（关闭时 403 `FORBIDDEN`） |
| `GET /health` | 探活；要 token 的话容器编排探不到，会一直判死 |
| `GET /docs`、`GET /openapi.json` | FastAPI 自带；**生产环境应关闭**（`docs_url=None`） |

### 7.5 密码与账号

- 密码哈希：scrypt（`n=2**14, r=8, p=1`），存 `盐hex:哈希hex`，**不可逆** —— 管理端也看不到明文
- **注册**：`POST /auth/register`（§7.1.1），受 `ALLOW_SIGNUP` 开关控制，默认关闭
- **改密码**：不提供接口，用 `scripts/set_password.py`（运维动作，少一个暴露面）
- **停用账号**（`is_active=false`）：只拦新登录，已签发 token 到期前仍有效（无状态方案的已知缺陷，见 ARCH §12.4）

---

## 8. 变更记录

| 版本 | 日期 | 改了什么 |
|---|---|---|
| v1 | 2026-11-03 | 初版 |
| v2 | 2026-11-03 | `generate` / `confirm` 改 SSE；加 `request_id`；加 `ping` / `end` 事件；表名加 `df_` 前缀 |
| v3 | 2026-11-04 | 新增 §5 学习空间与对话（空间 CRUD / 对话 / 消息 SSE / 资料占位）；加实现顺序；checkins 的 `mood` 改为可空不必传 |
| v3.1 | 2026-11-10 | 补 `df_trace` 表（评估口子）；补 `GET /checkins` 的 `days` 参数类型/默认值/范围 |
| v3.2 | 2026-11-11 | `INVALID_INPUT` 400 → 422；错误码表补 `SPACE_EXISTS` / `SPACE_NOT_FOUND` / `CONFLICT` / `INTERNAL`；`DELETE /spaces/{id}` 补 404 与归属规则 |
| v3.3 | 2026-11-11 | 补 `CONVERSATION_NOT_FOUND`；对话/消息接口写明二级归属校验与"第一阶段不分页"；**全文重排为统一编号 + 每接口「请求/字段表/响应/注意」格式** |
| v3.4 | 2026-11-11 | `POST /spaces/{id}/conversations` 的 `title` 改为**可选**（默认「新对话」）；新增自动改名规则 + `title` SSE 事件（B 方案：取前 14 字；C 方案 LLM 起名留后） |
| v3.5 | 2026-11-11 | `POST /checkins` 的 `mood` / `note` 明确为**前端暂无输入入口，不传存 `null`**（原写"默认 normal"与数据模型可空、前端已砍选择器的事实矛盾） |
| v3.6 | 2026-11-12 | §4.7 补 SSE 事件表的**载荷示例**列 + 完整报文示例 + `ping` / `error` 两行（原来只有 4 个事件且没有载荷，看不出发什么） |
| v3.7 | 2026-11-13 | 新增 §4.7 `DELETE /conversations/{id}`（级联删消息、404 语义同空间删除） |
| v3.8 | 2026-11-14 | 新增 §5.8 `df_document_chunk`（RAG 语料表）；§5.7 数据库说明更新为 compose 命名卷 |
| v3.9 | 2026-11-17 | 新增 §4.10 `GET /documents`（资料库列表）与 §5.9 `df_document`（文档表）；§6.1 第 7 步标完成并补实测数据；记录 `ingest_document` 自建 session 的技术债 |
| v3.10 | 2026-11-17 | 新增 §4.11 `POST /documents`（上传入库，同步版，含 4 个错误码与三条已知限制）；**§4.9 作废**（资料库按用户隔离，不按空间，原设计会让同一份资料按空间重复存）；`content_hash` 明确为解析后文本的 sha256 |
| v3.11 | 2026-11-17 | 上传链路打通并实测（`.txt`→400 / 21MB→413 / md→201 且 0.77 秒 / 同名幂等）；`UnsupportedFormat` / `FileTooLarge` / `ParseFailed` / `UpstreamError` 四个异常类接入现有 `DomainError` 体系；§4.11 补实测数据；路线图第 8、9 步合并推进 |
| v3.12 | 2026-11-17 | 新增 §4.12 `GET /documents/{id}`（单篇详情，含 `raw_text`）与 `DOCUMENT_NOT_FOUND`；§4.10 列表补 `id` 字段；注明 `raw_text` 是 deferred 列、查询需 `undefer` |
| v3.13 | 2026-11-17 | 新增 §4.13 `DELETE /documents/{id}`（两表同事务删；**无外键，必须手动删 chunk，否则留下可被检索的孤儿向量**）|
| v3.14 | 2026-11-18 | §4.8 新增 `sources` SSE 事件（RAG 召回明细：`chunk_id` / `source_name` / `heading` / `score` / `snippet`；**不下发 content 全文与 embedding，无命中不推**，必须在首个 `delta` 前且只推一次；`chunk_id` 暂不能跳详情——chunk 无 `document_id`）；路线图第 8/9/10 步标完成，新增第 11 步「引用来源展示」 |
| v3.15 | 2026-11-19 | `sources` 的 `snippet`（截 120 字）**改为 `content`（完整正文）**——实测 chunk 正文开头就是它自己的标题，120 字里 80 字是标题，浮层等于空白；4 条全文约 2.4 KB，载荷可忽略。撤回「不下发 content 全文」这条约束 |
| v3.16 | 2026-11-19 | **引用明细落库**：`df_message` 新增 `sources jsonb`（迁移 `8c5953960df6`），§5.5 补齐 `kind` / `interrupted` 两列（文档早先漏了）；§4.6 响应新增 `sources` 字段。此前引用只活在当次 SSE 流里，一刷新角标就没了 |
| v3.17 | 2026-11-23 | §4.8 `sources.items[]` 新增 **`backfilled`**（bool）：按节回填上线后，`items` 里可能混有「同节兄弟块」——它们不是检索命中，`score` 恒为 `0.0`。前端据此显示「同节补充」而非 `0.00`，且**统计"已找到 N 篇资料"时只数 `backfilled === false`**。角标编号不变（`[n]` ↔ `items[n-1]` 严格同序，回填块在尾部） |
| v3.18 | 2026-11-24 | **真鉴权落地**：新增 §7（`POST /auth/login` 签发 JWT + 全站 `Authorization: Bearer`）；错误码补 `UNAUTHORIZED` / `INVALID_CREDENTIALS` / `FORBIDDEN`；§0.1 鉴权口径改写，`X-User-Id` 标废弃并给出三阶段退场计划（回退分支必须删，否则是后门）；新增 §5.10 `df_user`；变更记录章节顺延为 §8 |
| v3.19 | 2026-11-24 | 新增 §7.1.1 `POST /auth/register`（注册即登录，返回与 §7.1 同形状；受 `ALLOW_SIGNUP` 开关控制，默认关闭）+ 错误码 `USERNAME_EXISTS`；**§7.3 过渡期结束**：`X-User-Id` 回退分支已删除，只认 Bearer（`X-User-Id: 1` 现在 401）；`LoginIn.username` 上限 50 → 32 对齐 `varchar(32)`；§7.5 改密码改为脚本 |
| v3.20 | 2026-11-25 | **`thread_id` 口径修正（与 ADR-007 / ARCH §4.3 对齐）**：`thread_id = str(conversation_id)`，作废旧示例里的计划独立 thread（`plan-u1-...`）；§2.2 新增**必填** `conversation_id`（不接受服务端隐式建会话，会撞 `df_conversation.space_id` 外键）；§2.2 响应补「`thread_id` 原样回传」说明；§2.3 记录刷新丢 `thread_id` 的已知限制与重生成约定；§2.4 明确只返回 `approved` 计划、草案不落表；§5.2 `thread_id` 字段说明同步 |
| v3.21 | 2026-11-25 | **§2.3 `action` 对齐 LangChain v1 `HumanInTheLoopMiddleware` 三态**：`approve` / `revise` → **`approve` / `edit` / `reject`**；`revise` 拆成"直接改"（`edit` + 完整 `days`，走 `saving`→`approved`，不再生成一轮）与"换一版"（`reject` + `message`，理由回灌模型走 `revising`→`pending_approval`）；`feedback` 改名 `message` 且只在 `reject` 时必填；`days` 为完整计划、非增量补丁。理由：官方三态是事实标准，前端与后端两套语义迟早对不上 |
| v3.22 | 2026-11-25 | **新增 §2.5 计划 CRUD（4 个接口）**：`GET /plans`（列表，含历史）、`POST /plans`（**幂等**：同周覆盖，旧版转 `superseded`）、`PATCH /plans/{id}`（只能改 `approved`）、`DELETE /plans/{id}`；`PlanOut` 结构统一定义；错误码补 `PLAN_CONFLICT`(409) 并改写 `PLAN_NOT_FOUND` 含义（不再只指 `thread_id`）。定位：**用户直接读写**，与 §2.2/§2.3 的 AI 生成（SSE + 中断）并存，两条路共用 `services/plan_service.py` |
| v3.23 | 2026-11-26 | **新增 §4.6.1 对话内确认卡**：`GET /conversations/{id}/pending`（刷新后把卡捞回来）+ `POST /conversations/{id}/resume`（SSE，`decision=approve/reject`，`reject` 的理由回灌给模型重排）。背景：AI 在聊天里要写库（存/删计划）时用 `interrupt` 硬停，不再走"计划页 AI 生成"那条路 |
| v3.24 | 2026-11-26 | **新增 §4.6.2 用户设置与自带模型 Key（BYOK）**：`GET /settings/account`、`GET/PUT/DELETE /settings/llm`；Key 以 Fernet 密文入库、接口只回掩码、保存前先真发一次最小请求校验；`model` / `thinking_level` 在没配 Key 时同样生效（服务端 Key + 你的偏好） |
| v3.25 | 2026-11-26 | **把文档对齐代码（`api/v1/*.py` + `schemas/*.py` 逐条核过）**：① §2.2/§2.3 加「**未实现**」横幅 —— `POST /plans/generate` / `POST /plans/confirm` 在代码里不存在，2026-11-26 已改道对话内确认卡（§4.6.1），并记录真实 `resume` **只有 approve/reject、没有 `edit` 分支**这个缺口；② 补缺失接口：§4.14 记忆（`GET/PATCH/DELETE /memories`，三层作用域）、§4.15 空间科目（`df_subject`，打卡/计划/统计按科目聚合）、§4.16 手写笔记（`POST /spaces/{id}/notes`，同标题覆盖）、§4.17 空间版资料（`/spaces/{id}/documents`，并更正 §4.9 已作废的理由）、§4.6.2 补 `thinking_enabled` / `enabled_models` / `model_group` 与 `GET /settings/models/available`、§4.18 运维指标（`GET /admin/metrics`，此前整节缺失）；③ §4.8 SSE 事件表**增 `reasoning`**（qwen `reasoning_content`）与 `pending_approval`，并校正 `stage` 实际只有一个取值、`ping`/`error` **当前代码不推**、角标必须按 `items[].cite` 匹配而非数组下标（原"`[n]`↔`items[n-1]` 严格同序"作废）；④ §1 打卡补 `space_id`（含"不校验归属"的已知缺口）；⑤ 数据模型补 `space_id`（`df_study_record` / `df_study_plan` / `df_document` / `df_document_chunk`）与三张新表 `df_memory` / `df_subject` / `df_user_setting`；§0 补 `MEMORY_NOT_FOUND` / `SUBJECT_NOT_FOUND` / `SETTING_INVALID`；更正 `role` 的笔误（`auth.py` → `user`）。真实路由共 **39 条**（原口径"28 条"是漏数） |
| v3.26 | 2026-11-27 | **下线整套「思考/推理」契约**：生成模型换为 `deepseek-v4.1-flash-1017`（不返回 `reasoning_content`），删除 SSE `reasoning` 事件与 `df_user_setting.thinking_*` 两列（迁移 `e1f2a3b4c5d6`）；旧客户端再传 `thinking_level` / `thinking_enabled` 会被 Pydantic 忽略，不报 500 |
| v3.27 | 2026-11-27 | **决策层改结构化输出 + 新增 `thought` 过程事件**：agent 每步由 `with_structured_output(StepEnvelope)` 返回 `thought + (action \| final)`，动作合成 `AIMessage(tool_calls)` 交给原 `ToolNode`（工具/确认卡/引用/留痕全不改）；SSE 增 `thought`（`step` + `text`）并给出典型顺序 `thought → sources → thought → delta×N → end`；收工时单独一次普通流式调用写正文（方案②，`delta` 因此数量多、单条短）。⚠️ 旧实现的"一条 delta 装整段"已作废 |
| v3.28 | 2026-11-28 | **`resume` 支持 `edit`**：`decision` 三态（approve / edit / reject），`edit` 带 `days`（用户改后的整份条目），工具层校验后**直接落库、不再调模型**；超限（单项 ≤240 / 单日 ≤480 / 周一）返回 denied 并透出具体原因。补齐 §4.6.1 原「没有 edit 分支」的已知缺口 |
| v3.29 | 2026-11-28 | **计划改成按「天」算**：`start_date` 不必是周一；`days` 1~31 天；`PlanItem` 新增 `steps`（2~4 条动作）/ `refs`（笔记文件名）、`detail` 上限 300；`GET /plans/current` 改为「覆盖今天的那份优先」，不再按起始日倒序取第一条 |
| v3.30 | 2026-11-28 | **科目成为主组织维度**：`df_conversation` / `df_document` / `df_study_plan` / `df_study_record` 加 `subject_id`（可空 = 未分类，`ON DELETE SET NULL`）；新增 `GET /spaces/{id}/subjects/overview`（每科对话/资料/计划条数，未分类以 `id: null` 返回）；`POST /spaces/{id}/conversations` 接受 `subject_id`，列表支持 `?subject_id=` 过滤 |
| v3.31 | 2026-11-28 | 计划接入科目：`PlanOut` 返回 `subject_id`；保存时**从条目科目名自动推断**（所有条目同名才挂，混合科目留未分类）；`GET /plans` 与 `GET /plans/current` 支持 `?subject_id=` |
| v3.32 | 2026-11-28 | **题库（AI 出题）接口**：`POST /spaces/{id}/questions/generate`（从该科目笔记出 1~10 道单选）、`GET /questions`、`POST /questions/{id}/answer`（答错自动进错题本）、`GET /mistakes`、`GET /mistakes/due`（间隔复习到点）；`df_question` / `df_mistake` 两张新表，错题带掌握度 0~3 与 `next_review_at` |
| v3.33 | 2026-11-28 | **资料可改 + 题库删除**：`PATCH /documents/{id}`（改正文后重新切分+向量化）；`DELETE /questions/{id}`（删题，级联错题）、`DELETE /mistakes/{id}`（只移出错题本）；新增 §2.6 题库、§2.7 科目总览两节 |
| v3.34 | 2026-11-28 | **聊天里出题**：新增工具 `create_questions(count, topic)`（工具 14→15）+ SSE `quiz` 事件；`delta` 收紧为**只推 `write_answer` 节点的正文**（此前结构化决策时模型吐的工具参数 JSON 会被当成正文，已修） |
| v3.35 | 2026-11-28 | **答题讲解**：新增 `POST /conversations/{id}/quiz-followup`（SSE，不产生用户消息）；`quiz_feedback` 作为系统上下文注入、讲解轮跳过决策层直接写作；`delta` 增加开头 `thinking` 清洗 |
| v3.36 | 2026-11-30 | **计划 CRUD 修正 + 编辑入口**：`PlanCreate` 补 `space_id`（归属校验，非法空间 404）、`PlanOut`/`PlanCurrentOut` 补 `space_id`；`POST /plans` 契约字段明确为 `start_date`（不必周一，1~31 天）——此前前端误发 `week_start` 导致手动新建 422；PATCH 的 `days` 补日期升序/不重复/31 天范围校验（422），改条目后按 `subject` 重推科目归属 |
| v3.37 | 2026-11-30 | **运维补工具维度**：新增 `GET /admin/metrics/tools`（`df_trace kind='tool'`：四态分布、P50/P95、按工具分组、平均返回字数）；`denied` 是用户取消，不判成故障；前端运维页加"工具调用"面板 |
| v3.38 | 2026-11-30 | **题库第一阶段（标签 + 题型地基）**：`df_question` 加 `question_type`（默认 single）/ `answer` JSONB（老题由 `answer_index` 回填）/ `knowledge_tags` JSONB + GIN；`QuestionOut` 补三字段；`GET /questions` 支持 `question_type`/`tag`；新增 `GET /questions/tags`；出题结果带 1~3 个知识点标签 |
| v3.39 | 2026-11-30 | **题库多题型（多选 / 判断）**：出题 `types` 支持 `single/multiple/true_false`；`answer` 结构按题型（`index` / `indices` / `value`）；作答 body 四选一（`choice/choices/value/text`）；多选全对才算对；`answer_index` 改可空（多选为 NULL）；前端题库/练习支持多选与判断 |
| v3.40 | 2026-11-30 | **聊天多题型**：`create_questions` 新增 `types`（默认 single）；`quiz` 事件带 `question_type`；`QuizCard` 支持多选勾选+提交、判断两按钮；`quiz-followup` 的 `answers` 改为四选一 payload（`choice/choices/value/text`），讲评提纲按题型生成 |
| v3.41 | 2026-11-30 | **填空题型**：出题 `types` 增加 `fill`；题干用 `___` 标空，`answer.blanks` 存每空可接受写法；作答 body 支持 `{text}`（单空）/`{blanks}`（多空）；判分做全半角/空白归一化，分数与小数（`1/2` ↔ `0.5`）按数值等价；题库/练习/聊天卡片支持填空输入 |
| v3.42 | 2026-11-30 | **简答题 + rubric 判分**：出题 `types` 增加 `short`；`answer` 存 `reference/rubric/max_score`；`/questions/{id}/answer` 用模型逐采分点评分，返回 `score/max_score/feedback/points/attempt_id`；新增 `df_question_attempt` 存每次作答，`quiz-followup` 按 `attempt_id` 读判分结果，避免重复调用模型 |
| v3.43 | 2026-11-30 | **计算题 + SymPy 校验**：出题 `types` 增加 `calc`；`answer` 存 `final_answer`（多结果用 `;`）；作答 body 用 `{text, final}`；final 先过 SymPy 等价校验（支持 `x**2`、分数/小数、多结果），不等价直接判错；`AnswerOut/attempt` 增加 `final_ok`；前端题库/练习/聊天卡片支持计算题过程 + 最终答案 |
| v3.44 | 2026-12-01 | **review 修复 + `thread_id` 解耦**：`df_conversation.thread_id`（UUID hex，迁移 `a7b8c9d0e1f2`）取代 `str(conversation_id)`，checkpoint 清理按 UUID；SSE `error` 事件（chat / resume 整轮兜底，带 `code`）；`write_note` 支持 `subject`（只在当前空间内解析，确认卡带目标科目；确认期间科目被删 → `denied`，不是 FK 500）；新笔记先写 `df_document` 再写 chunk（修复合外键违约）；资料 PATCH 不带 `subject_id` 时不再把科目清空 |
| v3.45 | 2026-12-01 | **`df_trace.conversation_id`（迁移 `b8c9d0e1f2a3`）**：工具/检索留痕带上会话 id，Agent 评测按 `conversation_id` 精确关联工具调用；运维聚合接口不变。另：`eval/agent/` 40 条评测（20/12/8 三层）上线，`PlanTools.list_plans/delete_plan` 补空间过滤 |
| v3.46 | 2026-12-08 | **上传改异步 + 状态机（§4.11 / §4.11.1 / §4.17）**：`POST /documents` 与 `POST /spaces/{id}/documents` 只"收下"（落盘 + 建 `pending` 行 + 入队），返回 **`202`**，`DocumentOut` 补 `status` / `error_message` / `progress`；解析失败不再当场 400，改为后台置 `failed` + 原因；新增 `POST /documents/{id}/retry`（只能对 `failed`）；同名文件已在排队/处理中时复用原行、不重复起任务。**不加迁移**：`status` / `error_message` 两列早已存在，这次才真正用起来。技能层另见 `docs/SKILL.md`（`GET /skills`、SSE `skill` 事件、`df_message.meta.skill`） |
