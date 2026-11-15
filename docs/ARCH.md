# DeepFocus · 架构说明 v1

> **给未来的自己看，也给面试官看。**
>
> 每条决策都说清“为什么”，不写“就是这么规定”。

---

## 1. 一句话架构

> **一个 Python 进程里的分层应用：接口层薄、业务层管事务、Agent 层只管图，长任务用 SSE 边跑边推。**

---

## 2. 目录结构

```
E:\DeepFocus\
├── pyproject.toml / uv.lock          uv 项目（依赖声明 + 锁）
├── .env / .env.example               密钥，.env 不进 git
├── Dockerfile / docker-compose.yml   容器化
├── alembic.ini
├── Makefile                          常用命令（dev / migrate / test）
├── docs\
│   ├── API.md                        ⭐ 接口契约 v2
│   ├── ARCH.md                       本文件
│   └── adr\                          架构决策记录（ADR-001 ~ 005）
├── src\deepfocus\                    ⭐ src-layout
│   ├── main.py                       FastAPI 入口
│   ├── worker.py                     ⭐ 后台任务入口（第一阶段空着，占位）
│   ├── core\
│   │   ├── config.py                 配置（pydantic-settings，启动即校验）
│   │   ├── logging.py                结构化日志 + request_id 注入
│   │   ├── exceptions.py             DomainError 家族
│   │   └── middleware.py             Request-ID / 异常映射 / CORS
│   ├── api\
│   │   ├── router.py                 汇总子路由挂到 /api/v1
│   │   └── v1\
│   │       ├── checkins.py
│   │       ├── spaces.py             ⭐ v3：空间 CRUD + 对话列表
│   │       ├── conversations.py      ⭐ v3：消息存取 + 聊天 SSE
│   │       ├── plans.py              ⭐ SSE 端点在这
│   │       └── profile.py
│   ├── schemas\                      API 契约模型（Pydantic）
│   │   ├── checkin.py
│   │   ├── space.py                  ⭐ v3
│   │   ├── conversation.py           ⭐ v3（含消息）
│   │   ├── plan.py
│   │   └── common.py                 错误响应
│   ├── services\                     ⭐ 业务编排 + 事务边界
│   │   ├── checkin_service.py
│   │   ├── space_service.py          ⭐ v3
│   │   ├── conversation_service.py   ⭐ v3（对话 + 消息，含二级归属校验）
│   │   └── plan_service.py
│   ├── repositories\                 数据访问
│   │   ├── base.py
│   │   ├── checkin_repo.py
│   │   ├── space_repo.py             ⭐ v3
│   │   ├── conversation_repo.py      ⭐ v3（含 get_with_owner：JOIN space 校验归属）
│   │   ├── message_repo.py           ⭐ v3（一表一 repo）
│   │   └── plan_repo.py
│   ├── models\                       ORM
│   │   ├── base.py                   ⭐ DeclarativeBase + 约束命名约定
│   │   ├── space.py                  df_space（v3 新增）
│   │   ├── conversation.py           df_conversation（v3 新增）
│   │   ├── message.py                df_message（v3 新增）
│   │   ├── study_record.py           df_study_record（打卡）
│   │   ├── trace.py                  df_trace（⭐ 评估留口子：RAG 召回 / 工具调用）
│   │   └── plan.py                   df_study_plan（第二阶段再加）
│   ├── agent\                        ⭐ 图，不懂 HTTP / DB
│   │   ├── state.py                  TypedDict
│   │   ├── nodes.py                  analyze / draft / save
│   │   ├── prompts.py
│   │   ├── graph.py                  编译 + 对外两个函数
│   │   └── runtime.py                checkpointer / store 生命周期
│   └── deps.py                       FastAPI Depends 集合
├── migrations\                       Alembic 版本
├── tests\
│   ├── unit\                         纯函数、节点、schema
│   ├── integration\                  跑真 PG 的 repo / service
│   └── conftest.py
└── frontend\                         前端（我负责）
```

---

## 3. 五层职责与依赖方向

**⭐ 依赖**只能向下**，不能向上、不能横穿：**

```
        api  (接口层)
         ↓
      services  (业务编排)
       ↓      ↘
repositories   agent   (图)
       ↓
     models
```

| 层 | 只做 | 绝不做 |
|---|---|---|
| **api** | **HTTP 语义：解析入参、调 service、拼响应、SSE 推流** | ❌ 不写 SQL、不 import `langgraph`、不 `commit` |
| **services** | ⭐ **编排多个 repo + 调 agent + 事务边界** | ❌ 不碰 `Request`、不拼 JSON |
| **repositories** | **单表查询/写入，返回领域对象** | ❌ 不 `commit`、不做业务判断 |
| **models** | **表结构映射** | ❌ 不出现在 `api` 的返回里 |
| ⭐ **agent** | **图的构建与执行** | ❌ 不 import `fastapi`、不碰 DB session |

**⭐⭐ 核心规矩：**`agent/` 必须能脱离 FastAPI 单独跑** —— 这样它可单测、可搬到 `worker.py`、可换框架。**

---

## 4. 调用链（含 SSE）

### 4.1 普通接口（`POST /checkins`）

```
HTTP → middleware(分配 request_id)
     → api/v1/checkins.py       校验 schema
     → services/checkin_service 开事务
         → repositories/checkin_repo   INSERT
         → commit
     → 返回 201
```

### 4.2 ⭐ SSE 接口（`POST /plans/generate`）

```
HTTP → middleware
     → api/v1/plans.py         返回 StreamingResponse
         ↓
     services/plan_service.generate(user_id, week_start)
         ↓ 读最近 7 天打卡（repo）
         ↓ 调 agent.run_generate(...)
             ↓
         agent/graph.py  →  graph.astream_events(...)
             ↓  逐个 yield 事件
         plan_service 转成 SSE 事件（stage / pending_approval / approved）
         ↓
     SSE 推给前端 → 最后推 end
```

**⭐⭐ 关键：Agent 的 `interrupt` 不直接暴露给前端。`agent/graph.py` 把 `__interrupt__` 翻译成契约里的 `pending_approval` 事件。**

**⭐ 好处：前端不知道 LangGraph 的存在；以后换框架，只改 `agent/graph.py`。**

### 4.3 ⭐ 中断怎么落到 HTTP 上

```
POST /plans/generate
   agent 跑到 interrupt → 状态存进 PostgresSaver（thread_id）
   → graph 返回 __interrupt__
   → 翻译成 {"type":"pending_approval","thread_id":"..."}
   → 推给前端，流结束

POST /plans/confirm {thread_id, action, feedback}
   → graph.astream_events(Command(resume=...), config={thread_id})
   → 要么 approved（保存完），要么又一次 pending_approval（又改了）
```

**⭐ `thread_id` 语义（2026-11-15 修正，见 ADR-007）：**
- **一个 conversation = 一个 thread**（`thread_id = str(conversation_id)`），不是"一次计划生成一个 thread"
- **Plan 是 mode 不是 thread**：计划走同一张 StateGraph，`state.mode = "plan"`，条件路由到 plan 链
- confirm 时前端带回的是**同一个 conversation 的 thread_id**（它本来就属于这个对话）
- ⚠️ **禁止**：Plan 做成第二张图却共用 conversation 的 thread_id —— 两张 state 结构不同的图写同一 thread，channel 互相覆盖，状态错乱

---

## 5. 资源生命周期（`lifespan`）

**⭐ 这些东西**启动时建一次，全局复用**，不是每请求建：**

```python
@asynccontextmanager
async def lifespan(app):
    settings = load_settings()                 # ① 配置（缺字段直接崩）
    await init_db(settings.database_url)        # ② 连接池
    app.state.graph, app.state.store = await build_graph(settings)   # ③ ⭐ 图只编译一次
    yield
    await close_db()                            # ④ 释放
```

**⚠️ 反例：在路由函数里 `builder.compile()` —— 每次请求编译一次，慢几百毫秒，还泄漏连接。**

**⭐ `build_graph()` 放在 `agent/runtime.py`，返回 `(graph, store)`，`app.state` 挂上，`deps.py` 里用 `Depends` 取。**

---

## 6. 异常映射（路由里不写 try/except）

```python
# core/exceptions.py
class DomainError(Exception):
    code = "INTERNAL"; http_status = 500
    def __init__(self, message: str): self.message = message

class PlanNotFound(DomainError):
    code = "PLAN_NOT_FOUND"; http_status = 404

class AgentFailed(DomainError):
    code = "AGENT_FAILED"; http_status = 500
```

```python
# core/middleware.py 统一拦
@app.exception_handler(DomainError)
async def handle(request, exc):
    return JSONResponse(
        status_code=exc.http_status,
        content={"error": {"code": exc.code, "message": exc.message,
                           "request_id": request.state.request_id}},
    )
```

**⭐⭐ 业务层只管 `raise PlanNotFound("...")`，不用关心 HTTP 状态码。**

**⚠️ SSE 接口例外：**流已经开始推了就不能改状态码**，所以要在**推第一帧之前**把能失败的事做完（校验、查 thread_id），中途失败只能推 `error` 事件。**

---

## 7. 配置（启动即失败，而不是跑一半才崩）

```python
# core/config.py
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: Literal["dev", "prod"] = "dev"
    database_url: PostgresDsn
    llm_api_key: SecretStr
    llm_base_url: str
    llm_model: str = "deepseek-v4.1-flash"
    log_level: str = "INFO"
```

**⭐ 好处：少配一个环境变量，**服务启动就报错**，而不是跑到一半 `KeyError`。**

---

## 8. 测试策略（第一阶段只做前两层）

| 层 | 测什么 | 要不要 DB |
|---|---|---|
| ⭐ **unit** | **schema 校验、agent 节点函数（mock 模型）、SSE 事件构造** | ❌ 不要 |
| **integration** | **repo 的 SQL、service 的事务** | ✅ 要（测试库） |
| **e2e** | **整条 HTTP** | ✅ 要 |

**⭐ 第一阶段只写 `unit`**，把 `agent/nodes.py` 的纯逻辑测住 —— 这层最容易改坏，也最好测。

---

## 9. ADR（架构决策记录）

### ADR-001 用 uv 而不是 conda

- **背景**：需要环境隔离 + 依赖管理
- **选择**：uv（`pyproject.toml` + `uv.lock`）
- **理由**：快 10 倍、`pyproject.toml` 是 PEP 621 标准、不再依赖 conda 生态
- **代价**：需要理解“声明式依赖 + lock”这套（比 `pip install` 多一层概念）

### ADR-002 不拆 API / Agent 服务，但代码分两个入口

- **背景**：Agent 跑 10~30 秒，理论上该异步化
- **选择**：同进程 + **SSE 流式**；`main.py` 和 `worker.py` 共用 `services/` 与 `agent/`
- **理由**：单用户阶段拆服务是纯负担（队列、worker、任务状态机）
- **以后怎么拆**：把 `worker.py` 单独打包，`services/` `agent/` 一行不改

### ADR-003 计划生成改 SSE 而不是轮询

- **背景**：LLM 调用 10~30 秒，普通 JSON 会让用户干等
- **选择**：SSE（`text/event-stream`），推 `stage` / `pending_approval` / `approved`
- **理由**：HTTP 单向推送足够，比 WebSocket 轻；浏览器原生支持
- **代价**：前端要读流；中间件/代理要关缓冲

### ADR-004 全部用同一个 PG 库，业务表加 `df_` 前缀

- **背景**：`PostgresSaver` / `PostgresStore` 要 PG；业务数据也要 PG
- **选择**：一个库，业务表 `df_` 前缀
- **理由**：一个连接串、一个备份、事务可以跨（未来可能有用）
- **代价**：职责没物理隔离，靠命名约定

### ADR-005 数据库迁移用 Alembic

- **背景**：会反复改表，且部署环境已有数据
- **选择**：Alembic（`alembic revision --autogenerate`）
- **理由**：改表不怕丢数据；迁移脚本进 git，可回溯
- **代价**：每次改 model 要生成 + review 迁移脚本

### ADR-006 RAG 向量存储用 pgvector，不引 Milvus

- **背景**：RAG 需要向量存储；学习期用过 Milvus（`E://milvus`）
- **选择**：pgvector 扩展（PG 容器本身就是 pgvector 版），新表 `df_document_chunk`
- **理由**：一个库搞定业务数据+向量，不加运维组件；embedding 与 LLM 同供应商（DashScope）
- **代价**：超大规模检索有性能上限；向量列维度与模型绑定（换 embedding 模型 = 全量重算）

### ADR-007 执行态与投影双轨——checkpointer 是 AI 真相，`df_message` 是展示投影

> 2026-11-14 审查 → 2026-11-15 修订。第一版曾主张"chat 去 checkpointer、`df_message` 唯一真相"，**已否决**：与 agent-service-toolkit（4.5k★）、mirobody（生产）等社区实践相反，且未来上工具/推理后，纯文本重放会丢失 tool_calls 与 reasoning（mirobody 删除 424 行重放代码的原始教训）。

- **背景**：AI 回复曾同时存在于三处——checkpointer、生成器内的 `full` 字符串、`df_message`。`chat_stream` 只把当前一句放进 state，**历史实际由 checkpoint 按 `thread_id = conversation_id` 恢复**。三个故障：断开丢投影（`finally` 外才写）、删除会话留孤儿 thread、投影与 AI 记忆缺乏明确边界。
- **决策**：
  1. **双轨分工，写成不可违的三层铁律**（这是本 ADR 的核心，任何后续改动不得违反）：
     - **AI 上下文 → 只从 checkpoint 恢复**（`chat_stream` 只传当前一句）
     - **前端展示 → 只读 `df_message` 投影**
     - **`aget_state` → 只服务图执行与调试，永不进入 API 层**
  2. **断开容忍**：投影缺一句就是缺，前端把它渲染为「生成时连接中断」，**禁止回 checkpoint 补写**（补写即双写，双真相换个地方复活）。写入用 `asyncio.shield()` 保护，详见「代价」。
  3. **投影的消息形态**：`df_message` 增 `kind` 字段（可空，`chat` / `tool`），本期只写 `chat`；RAG 上线后按需写入 `tool` 摘要。投影**只记可读文本，不记原始 tool_calls JSON**（原始结构归 checkpoint）。
  4. **thread 语义统一**：**一个 conversation = 一个 thread**（`thread_id = str(conversation_id)`）。**Plan 是 mode 不是 thread**——实现形态必须是**一张 StateGraph + state 内 `mode` 字段 + 条件路由**（chat 链 / plan 链）。
     - ⚠️ **反例（禁止）**：Plan 做成第二张图却共用 conversation 的 `thread_id`——两张 state 结构不同的图往同一个 thread 写 checkpoint，channel 互相覆盖，状态直接错乱。
- **理由**：
  - 与社区主流一致：agent-service-toolkit 无消息表、历史全走 checkpoint；mirobody 明确注释「checkpointer for execution state, own table for the readable transcript 是标准生产形态」
  - 投影表不是"第二真相"，而是**降级的可查询副本**：搜索、统计、分页只能靠它（checkpoint 是 blob，不能 SQL 查询）
  - 保留 checkpointer = interrupt / 工具调用零重构；去掉 checkpointer 唯一省的是启动开销，代价是未来两次重构
- **代价 / 实现约束**：
  - **`finally` 里写库必须 `asyncio.shield()`**：客户端断开时 `CancelledError` 会传进 `finally`，其中新起的 `await`（新 session 写库）**可能被二次取消**，投影照样缺。`shield` = 给协程套保护罩：取消信号打在外层、内层继续执行到完成；外层 `await shield()` 处仍会收到 `CancelledError`，须吞掉且不依赖返回值。
  - 即便 shield，进程被强杀仍可能丢最后一句 —— **投影完整性是"尽力而为"**，在 ADR 里明确容忍，不引入补偿逻辑。
  - 删除会话时 `adelete_thread(str(conversation_id))`；checkpointer 为 None 或表不存在时视为已删（容错照 game-designer）。
  - 投影与 AI 记忆存在瞬时差（断开那一句）：**接受，不补偿**。
- **状态**：✅ 已决策（2026-11-15）。实施项：①`conversations.py` 的 `save_assistant_message` 进 `finally` + `asyncio.shield`；②`delete_conversation` 增 `adelete_thread`；③`df_message` 加 `kind` 列；④ARCH §4.3 thread 语义改为"一个对话一个 thread、Plan 是 mode"。

---

## 10. 第一阶段**不**做什么

| 不做 | 为什么 |
|---|---|
| ❌ **多租户权限体系** | 用 `X-User-Id` 头先跑通 |
| ❌ **Redis / 任务队列** | 没有并发压力 |
| ❌ **限流 / 熔断 / 重试框架** | 先有需求再加 |
| ~~❌ 本地 Docker~~ | **✅ 已完成**（2026-11-14 compose 双容器 + 命名卷，一条命令拉起） |
| ~~❌ 前端工程化~~ | **✅ 已完成**（2026-11-13 迁 Vue3+Vite，`web/`） |
| ❌ **`worker.py` 的实际任务** | 目录占位，周报功能时再写 |

**⭐⭐ 这些不是“不重要”，是“现在做会拖慢核心闭环”。核心闭环跑通后再加，每个都有明确的触发条件。**

## 11. 当前状态与路线图（2026-11-14 更新）

### 已完成（核心闭环 + 容器化）

| 项 | 状态 |
|---|---|
| 五张业务表 + 空间 CRUD + 对话/消息 + 打卡 | ✅ |
| 删除对话 / 删除空间（级联） | ✅ |
| 聊天 SSE（LangGraph + qwen 真回答） | ✅ |
| 前端 Vue3 + Vite（6 页，接全部接口） | ✅ |
| 容器化：compose 双容器 + 命名卷 pgdata + 密钥挂载 | ✅ |
| `df_document_chunk` RAG 语料表（vector 1024） | ✅ 表已建，数据未入库 |

### 下一步（按顺序）

| 步 | 做什么 | 为什么 |
|---|---|---|
| 1 | RAG 入库管道（笔记 → chunk → embedding → 入库） | 功能缺口：界面"RAG 待接入"的欠条 |
| 2 | 检索节点（top-k 注入 chat prompt） | 让 chat 有知识库支撑 |
| 3 | trace 落库（rag / tool） | 评估体系的数据来源 |
| 4 | 评估体系（召回率 / 工具调用准确率） | 学长星辰：面试必问② |
| 5 | 阶段 2：Redis / pytest / 幂等 / 日志 | 工程能力四件套（2026-12） |

### 相关文档

- 接口契约：`docs/API.md` v3.8（§5.8 RAG 语料表 / §6.1 状态与路线）
- Docker 学习笔记：`E://mjxstudy//06_Linux与部署//04_Docker实战.md`
