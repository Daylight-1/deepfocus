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

**⭐ `thread_id` 是“这一次计划生成会话”的标识，前端存起来，confirm 时带回。**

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

---

## 10. 第一阶段**不**做什么

| 不做 | 为什么 |
|---|---|
| ❌ **多租户权限体系** | 用 `X-User-Id` 头先跑通 |
| ❌ **Redis / 任务队列** | 没有并发压力 |
| ❌ **限流 / 熔断 / 重试框架** | 先有需求再加 |
| ❌ **多环境部署流水线** | 本地 Docker 起得来就够 |
| ❌ **前端工程化（Vue/React）** | 单页 HTML 能演示 |
| ❌ **`worker.py` 的实际任务** | 目录占位，周报功能时再写 |

**⭐⭐ 这些不是“不重要”，是“现在做会拖慢核心闭环”。核心闭环跑通后再加，每个都有明确的触发条件。**
