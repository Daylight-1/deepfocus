# DeepFocus · 接口契约 v2

> **前后端都按这份文档干活。改契约要双方同意。**
>
> **v2 变更：`/plans/generate` 和 `/plans/confirm` 改为 SSE 流式（这两个接口要调 LLM，耗时 10~30 秒）。**

---

## 0. 通用约定

| 项 | 值 |
|---|---|
| **Base URL** | `http://127.0.0.1:8000/api/v1` |
| **编码** | `application/json; charset=utf-8` |
| **鉴权（第一阶段）** | 请求头 `X-User-Id: <int>`，后端直接取用，不做校验 |
| **鉴权（以后）** | 换成 `Authorization: Bearer <jwt>`，接口形状不变 |

### 统一错误格式（普通 JSON 接口）

```json
{ "error": { "code": "PLAN_NOT_FOUND", "message": "没有待确认的计划", "request_id": "req_8f3a" } }
```

**⭐ `request_id` 必须返回 —— 用户报错时报这个 id，你按它查日志。**

| code | HTTP | 含义 |
|---|---|---|
| `INVALID_INPUT` | 400 | 参数不合法 |
| `PLAN_NOT_FOUND` | 404 | thread_id 不存在或已结束 |
| `AGENT_FAILED` | 500 | Agent 执行异常 |
| `LLM_TIMEOUT` | 504 | 模型超时 |
| `UPSTREAM_ERROR` | 502 | 依赖服务异常 |

---

## 1. 打卡（普通 JSON）

### `POST /checkins`

**请求**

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
| `date` | string | ✅ | `YYYY-MM-DD` |
| `subject` | string | ✅ | 1~50 字 |
| `duration_minutes` | int | ✅ | 1~1440 |
| `mood` | string | ❌ | `great`/`good`/`normal`/`tired`，默认 `normal` |
| `note` | string | ❌ | ≤200 字 |

**响应 `201`**

```json
{
  "id": 128, "date": "2026-11-03", "subject": "LangGraph",
  "duration_minutes": 90, "mood": "good", "note": "",
  "created_at": "2026-11-03T18:40:00+08:00"
}
```

### `GET /checkins?days=7`

**查询参数**

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `days` | int | ❌ | 往前推的天数，默认 `7`，范围 `1~365`；越界返回 `400 INVALID_INPUT` |

**响应 `200`**

```json
{
  "records": [
    { "id": 128, "date": "2026-11-03", "subject": "LangGraph", "duration_minutes": 90, "mood": "good", "note": "" }
  ],
  "summary": {
    "total_minutes": 420,
    "days_active": 5,
    "streak": 3,
    "by_subject": [ { "subject": "LangGraph", "minutes": 240 } ],
    "by_date": [
      { "date": "2026-10-28", "minutes": 60 },
      { "date": "2026-10-29", "minutes": 0 }
    ]
  }
}
```

**⭐ `by_date` 必须补齐无记录的日期（`minutes: 0`），前端画图直接用。**

---

## 2. ⭐⭐ 计划（SSE 流式）

> **这两个接口都会调 LLM，耗时 10~30 秒，用 SSE 边跑边推。**

### 2.1 SSE 通用约定

| 项 | 规则 |
|---|---|
| **Content-Type** | `text/event-stream; charset=utf-8` |
| **格式** | 每条事件 `data: <json>\n\n`（⭐ 两个换行） |
| **心跳** | ⭐ 每 15 秒推 `data: {"type":"ping"}\n\n`，防止代理断连 |
| **结束** | ⭐ 最后推 `data: {"type":"end"}\n\n`，前端收到后主动 `close()` |
| **错误** | 中途出错推 `data: {"type":"error","code":"...","message":"..."}\n\n`，然后 `end` |

**⭐ 事件类型总表（`type` 字段区分）：**

| type | 时机 | 载荷 |
|---|---|---|
| `stage` | 执行中，可多次 | `stage` + `message`（给用户看的中文进度） |
| `pending_approval` | ⭐ 中断了，等你确认 | `thread_id` + `revision_round` + `question` + `draft` |
| `approved` | 计划已生效 | `plan_id` + `plan` |
| `ping` | 心跳 | 无 |
| `error` | 出错 | `code` + `message` |
| `end` | 流结束 | 无 |

**⭐ `stage` 的取值（前端可用固定文案，不必依赖 message）：**

| stage | 含义 |
|---|---|
| `reading` | 读取打卡数据 |
| `analyzing` | 分析薄弱点 |
| `drafting` | 生成草案 |
| `saving` | 保存计划 |
| `revising` | 按意见重排 |

### 2.2 `POST /plans/generate`

**请求** `application/json`

```json
{ "week_start": "2026-11-09" }
```

**响应 `200` `text/event-stream`，事件序列示例：**

```
data: {"type":"stage","stage":"reading","message":"正在读取最近 7 天打卡…"}

data: {"type":"stage","stage":"analyzing","message":"分析薄弱科目…"}

data: {"type":"stage","stage":"drafting","message":"生成计划草案…"}

data: {"type":"pending_approval","thread_id":"plan-u1-20261109-a3f2","revision_round":0,"question":"这样安排行吗？你最近 LangGraph 掉了两天，我放到了周一和周六。","draft":{"week_start":"2026-11-09","days":[{"date":"2026-11-09","dow":"周一","items":[{"subject":"LangGraph","minutes":90,"reason":"中断章掌握一般，补一次"}]}],"note":"总计 8.2 小时"}}

data: {"type":"end"}

```

**⭐ 若 AI 认为无需确认，把 `pending_approval` 换成：**

```
data: {"type":"approved","plan_id":42,"plan":{"week_start":"...","days":[...],"note":"..."}}
```

### 2.3 `POST /plans/confirm`

**请求** `application/json`

```json
{
  "thread_id": "plan-u1-20261109-a3f2",
  "action": "revise",
  "feedback": "周三晚上我确实没空，但周日下午可以加两小时"
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `thread_id` | string | ✅ | 上一轮拿到的 |
| `action` | string | ✅ | `approve` / `revise` |
| `feedback` | string | ⚠️ | `revise` 时必填，≤200 字 |

**响应 `text/event-stream`：**

- `action=approve` → `stage(saving)` → `approved` → `end`
- `action=revise` → `stage(revising)` → `pending_approval`（`revision_round` +1）→ `end`

**⚠️ `thread_id` 过期/已 approve → 推 `error` + `code: PLAN_NOT_FOUND`，然后 `end`。**

### 2.4 `GET /plans/current`（普通 JSON）

```json
{
  "plan_id": 42, "week_start": "2026-11-09",
  "days": [ ... ], "note": "...",
  "created_at": "2026-11-03T18:45:00+08:00"
}
```

**⭐ 没有生效计划时返回 `{"plan_id": null}`，不要 404。**

---

## 3. 用户偏好（普通 JSON）

### `GET /profile`

```json
{
  "user_id": 1, "nickname": "小鑫",
  "preferences": [
    { "key": "学习时段", "value": "晚上 20:00–22:00" },
    { "key": "避开", "value": "周三晚上" }
  ]
}
```

**⭐ 来自 LangGraph `store`（`namespace = ("preferences", user_id)`），Agent 生成计划时读它。**

---

## 4. 数据模型

### `df_study_record`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | 索引 `(user_id, date)` |
| `date` | date | |
| `subject` | varchar(50) | |
| `duration_minutes` | int | 1~1440 |
| `mood` | varchar(10) | |
| `note` | text | 可空 |
| `created_at` | timestamptz | 默认 `now()` |

### `df_study_plan`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | |
| `week_start` | date | 部分唯一索引 `(user_id, week_start) where status='approved'` |
| `days` | jsonb | 计划正文 |
| `note` | text | |
| `status` | varchar(20) | `draft` / `approved` / `superseded` |
| `thread_id` | varchar(80) | ⭐ 对应 LangGraph 会话 |
| `created_at` | timestamptz | |

**⭐ 每次 approve：旧计划 `approved → superseded`，新计划 `draft → approved`（同一事务）。**

### `df_space`（v3）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | 唯一索引 `(user_id, name)` |
| `name` | varchar(12) | 空间名 |
| `created_at` | timestamptz | 默认 `now()` |

### `df_conversation`（v3）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `space_id` | bigint FK → `df_space` | **ON DELETE CASCADE** |
| `title` | varchar(30) | 首条消息前 14 字 |
| `created_at` | timestamptz | 索引 `(space_id, created_at)` |

### `df_message`（v3）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `conversation_id` | bigint FK → `df_conversation` | **ON DELETE CASCADE** |
| `role` | varchar(10) | `user` / `assistant` |
| `content` | text | |
| `created_at` | timestamptz | 索引 `(conversation_id, id)` |

### `df_trace`（v3.1，⭐ 评估体系留口子）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | bigint | 索引 `(user_id, created_at)` |
| `kind` | varchar(20) | `rag`（检索）/ `tool`（工具调用）/ `chat`（整轮对话） |
| `query` | text | 可空，检索词或用户输入 |
| `payload` | jsonb | 结构化明细：召回的 chunk id + 分数 / 工具名+参数+返回 / token 数 |
| `latency_ms` | int | 可空，这一段的耗时 |
| `created_at` | timestamptz | 默认 `now()` |

**⭐ 这张表第一阶段只写不读**——先攒数据，等核心闭环跑通后做 RAG 召回率 / Agent 工具调用准确率的评估，数据就从这儿出。

### LangGraph 侧

- **检查点**：`PostgresSaver`，表由它自建（`checkpoints` 等），不手改
- **偏好**：`PostgresStore`，`namespace = ("preferences", user_id)`

**⭐ 全部用同一个 PG 库（`E:\pg` 环境），业务表加 `df_` 前缀区分。**

---

## 5. 学习空间与对话（v3 新增）

> **前端目前的 localStorage 结构就是这几个接口的需求说明书**：
> `df.spaces`（空间列表）→ 空间接口；`df.convs[空间名] = [{id,title,when,msgs:[{who,text,when}]}]` → 对话与消息接口。
> 前端切到真接口时，把读写 localStorage 换成 fetch 即可，数据形状一致。

### `GET /spaces`

**响应 `200`**

```json
[ { "id": 1, "name": "LangGraph", "created_at": "2026-11-04T10:00:00+08:00" } ]
```

### `POST /spaces`

**请求** `{ "name": "数据结构" }`（1~12 字；同一用户下重名 → `409 SPACE_EXISTS`）

**响应 `201`**：单个空间对象（同上）

### `DELETE /spaces/{space_id}`

级联删除该空间下的对话与消息。**响应 `204`**。

### `GET /spaces/{space_id}/conversations`

**响应 `200`**（按创建时间倒序，前端侧栏直接用）

```json
[ { "id": 91, "title": "检查点和 thread_id 什么关系", "created_at": "..." } ]
```

### `POST /spaces/{space_id}/conversations`

**请求** `{ "title": "..." }`（前端发首条消息时创建，标题=消息前 14 字）

**响应 `201`**：`{ "id": 92, "title": "...", "created_at": "..." }`

### `GET /conversations/{conversation_id}/messages`

**响应 `200`**

```json
[ { "id": 1, "role": "user", "content": "...", "created_at": "..." },
  { "id": 2, "role": "assistant", "content": "...", "created_at": "..." } ]
```

### `POST /conversations/{conversation_id}/messages`（SSE）⭐

**聊天主接口，整个项目的 LangGraph 主战场。**

流程：用户消息**先落库** → LangGraph 生成（检索空间资料 → 流式回答）→ 生成完毕后 assistant 消息**落库**。

SSE 事件序列：`stage`（`检索`/`重排`/`生成`）→ `delta`（增量文本，多次）→ `end`
错误：复用第 0 节统一错误格式。
出题等结构化输出以后加 `quiz` 事件，v3 先不做。

### `POST /spaces/{space_id}/documents`（占位）

RAG 资料挂载。**v3 只建表不实现检索**，形状先定：请求 `{"filename": "..."}` → `201`。

---

## 6. 建议实现顺序（v3 新增）

| 步 | 做什么 | 为什么这个顺序 |
|---|---|---|
| 1 | 骨架 + `/health`（lifespan、错误中间件） | 让服务先跑起来 |
| 2 | models + Alembic：`df_space` / `df_conversation` / `df_message` / `df_study_record` | 表是后面一切的地基 |
| 3 | 空间 CRUD（§5 前三个接口） | 最简单的增删查，用来把分层跑顺 |
| 4 | `POST /checkins` + `GET /checkins?days=364` | 主页计时结束上报 + 52 周热力图 |
| 5 | 对话列表与消息存取（§5 中间三个） | 把前端的 localStorage 搬进库 |
| 6 | `POST .../messages` SSE 接 LangGraph | 第一个真正调模型的接口 |
| 7 | plans SSE（§2） | 最复杂，放最后 |

---

## 7. 变更记录

| 版本 | 日期 | 改了什么 |
|---|---|---|
| v1 | 2026-11-03 | 初版 |
| v2 | 2026-11-03 | ⭐ **`generate` / `confirm` 改 SSE**；加 `request_id`；加 `ping` / `end` 事件；表名加 `df_` 前缀 |
| v3 | 2026-11-04 | ⭐ **新增 §5 学习空间与对话**（空间 CRUD / 对话 / 消息 SSE / 资料占位）；§6 实现顺序；checkins 的 `mood` 前端已砍状态选择，改为可空不必传 |
| v3.1 | 2026-11-10 | 补 `df_trace` 表（评估口子）；补 `GET /checkins` 的 `days` 参数类型/默认值/范围 |
