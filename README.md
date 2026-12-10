# DeepFocus

> 把学习笔记变成**可检索、可执行、可验收**的个人学习 Agent。

DeepFocus 是一个 AI 辅助学习工作台：它不只回答问题，还能在你的笔记里找依据、排学习计划、出题、记录错题、维护记忆，并在写操作前停下来让你确认。

[![CI](https://github.com/Daylight-1/deepfocus/actions/workflows/ci.yml/badge.svg)](https://github.com/Daylight-1/deepfocus/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.162-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1C3C3C)
![Vue](https://img.shields.io/badge/Vue-3.5-42B883?logo=vue.js&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)

---

## 这个项目解决什么问题

大多数“AI 学习助手”停在“把文件丢给模型问答”。真实使用时会遇到三个问题：

1. **回答没有依据**：模型说得像真的，但你的笔记里没有这句话；
2. **学习没有状态**：计划、打卡、错题、复习各自为政，聊完就断；
3. **Agent 会乱来**：写错笔记、删错东西、跑偏、烧 token，用户不敢放手。

DeepFocus 的做法不是“写一个更长的 prompt”，而是把 **检索、状态、确认、预算、评测** 都做成系统的一部分：

> 不是让 Agent 会聊天，而是让它围绕你的学习数据把事做完，并且不失控。

## 它和普通 RAG 问答的区别

| | 普通 RAG 问答 | DeepFocus |
|---|---|---|
| 数据 | 上传文档 → 检索 → 回答 | 笔记 + 计划 + 打卡 + 错题 + 记忆 |
| 动作 | 只读 | 可写笔记、排计划、出题、删除，写操作要确认 |
| 状态 | 一次会话 | `thread_id` + Postgres checkpointer，断了能接 |
| 长任务 | 无预算 | 8 轮工具预算 + `recursion_limit` + fallback |
| 质量 | 看回答像不像 | 程序检查 + LLM 裁判 + 真实笔记基线 |
| 安全 | 基本没有 | 空间隔离、工具四态、只读闸、注入防护 |

---

## 核心能力

| 能力 | 说明 |
|---|---|
| 学习空间 / 科目 | 多空间隔离；笔记、计划、打卡、记忆都带 `space_id` |
| 笔记与 RAG | Markdown/PDF 等上传、切分、pgvector 检索、混合检索 + rerank、引用来源 |
| 聊天 Agent | LangGraph **9 节点**（2 个由 flag 控制）；16 个工具；结构化决策 + 独立写作 + 验收 |
| 人工确认（HITL） | 写笔记、删笔记、存计划前弹确认卡；拒绝不落库 |
| 计划 | 按天排、约束校验、确认卡、编辑、拒绝、历史版本 |
| 题库 / 错题 | 六题型、AI 出题、判分、错题本、间隔复习 |
| 记忆 | 全局 / 空间 / 会话三层；可主动记，但写入后告知用户 |
| 长任务控制 | **TaskSpec 合同 + Todo 步骤 + accept 验收 + supervisor 管控**；失败最多修 1 次 |
| 技能（Skill） | `SKILL.md` 定义的按需指令 + 工具白名单；内置 `study-plan` / `mistake-review`；`/技能名` 触发，未知技能直接报错 |
| 可观测 | 检索与工具调用 P50/P95；`df_trace` 记录每次工具调用 |
| 评测 | 回归 40 + 能力 18 + 故障 2 + 真实笔记 30；程序检查 + LLM 裁判 |

---

## 架构

```mermaid
flowchart LR
    UI["Vue 3 + Vite"] -->|REST / SSE| API["FastAPI"]
    API --> Auth["JWT + space / subject"]
    API --> RAG["RAG pipeline"]
    API --> Agent["LangGraph Agent"]

    RAG --> PG[("PostgreSQL + pgvector")]
    Agent --> Tools["15 tools"]
    Agent --> Memory["3-layer memory"]
    Agent --> CP[("checkpoints")]
    Agent --> LLM["LLM API"]

    Tools --> PG
    Memory --> PG
```

### Agent 图

主图 **9 个节点**，只有 **2 条静态边**（`START→dispatch`、`tools→after_tools`），其余跳转全由节点自己 `Command(goto=…)` 决定：

| 节点 | 做什么 |
|---|---|
| `dispatch` | 入口：校验 context、清零计数、建 TaskSpec、处理历史压缩 |
| `planner` | **多智能体（默认关）**：开干前把请求拆成 2~4 步，注入系统提示；flag 关时零模型调用放行 |
| `chat_model` | 结构化决策：`thought + (action \| final)` |
| `tools` | 执行 16 个工具；写操作走 `interrupt` 确认 |
| `after_tools` | 工具回写、预算/终止判断 |
| `write_answer` | 把最终要点写成正文，SSE 流式输出 |
| `reviewer` | **多智能体（默认关）**：写完查四件事（答非所问/没依据/合同没兑现/硬伤），打回最多 1 轮 |
| `accept` | 按 TaskSpec 验收；失败最多修 1 次，再失败 fallback |
| `fallback` | 超预算/验收失败时给可解释的收尾，不硬交 |

**怎么数才不会说错**（面试口径，跟代码一致）：

- **9 个节点** = 7 个固定参与 + 2 个 flag 控制（`planner` / `reviewer`，默认关时**零模型调用**、只做一次判断就放行）；
- **一轮最短路径**只有 4 个节点：`dispatch → chat_model → write_answer → accept`（闲聊不检索、不写库）；
- **概念上 5 个阶段**：进门（dispatch）→ 决策（chat_model）→ 执行（tools + after_tools）→ 交付（write_answer）→ 收口（reviewer → accept → fallback）。
  "阶段"是讲给人听的，"9 个节点"才是代码里 `add_node` 的真实数量 —— 两者别混着说。

> `planner` / `reviewer` **始终注册在图里**，`AGENT_MULTI_AGENT_ENABLED=false`（默认）时只做一次判断就放行 ——
> 所以形状恒定、没有不可达节点，flag 关时行为等同单 Agent。见 [`docs/AGENT.md` §5.13](docs/AGENT.md)。
> 这个数量有 precheck 守着：`python scripts/precheck/check_graph_nodes.py`（节点集合 + 静态边 + 最短路径）。

### 一条消息的生命周期

```mermaid
sequenceDiagram
    participant U as Vue
    participant A as FastAPI
    participant G as LangGraph
    participant T as ToolBox
    participant P as PostgreSQL

    U->>A: POST /messages (SSE)
    A->>G: astream(inputs, thread_id)
    G->>T: tool call
    T->>P: read / write
    P-->>T: data
    T-->>G: ok / empty / degraded / denied
    G-->>A: thought / sources / delta
    A-->>U: SSE
```

### Agent 的运行控制

- **预算**：最多 8 轮工具调用；`recursion_limit=36`；
- **确认**：写/删/计划必须人工点头；
- **边界**：工具按 `space_id` 隔离；越权返回 `denied`；
- **恢复**：`thread_id` + Postgres checkpointer，断点能接；
- **降级**：工具 `empty/degraded/denied` 四态，查不到就说查不到；
- **只读**：评测/演示可设 `EVAL_READ_ONLY=1`，写工具在 ToolBox 入口直接拒绝。

---

## 技术栈

| 层 | 技术 |
|---|---|
| 前端 | Vue 3、Vite、marked、DOMPurify |
| API | FastAPI、Pydantic v2、SSE |
| Agent | LangGraph、LangChain、PostgreSQL checkpointer |
| 检索 | pgvector、混合检索、rerank、按节回填 |
| 数据 | PostgreSQL 16 + pgvector、SQLAlchemy async、Alembic |
| LLM | OpenAI-compatible API（BYOK） |
| 测试 | pytest（228 passed + 1 xfailed） |
| CI | GitHub Actions（后端测试 + 迁移 + 图检查 + 前端构建 + 镜像构建） |

---

## MCP 只读工具层

DeepFocus 有一个独立 MCP Server，先只暴露 5 个只读工具：

![MCP 拓扑](docs/images/mcp-architecture.svg)

```text
search_notes
read_note
list_plans
get_study_stats
get_note_metadata   # MCP-only，本地 ALL_TOOLS 没有
```

```text
Agent → McpToolBox（client proxy）→ MCP Server → PostgreSQL
                    └──────────────→ 本地 ToolBox（fallback）
```

模型看到的只读工具描述来自 MCP `tools/list`；本地其余工具（写笔记、计划、出题、记忆等）继续保留。`get_note_metadata` 只存在于 MCP，用来验证动态工具执行。

详细设计、JWT 边界、动态图和 title resolver：见 [`docs/MCP.md`](docs/MCP.md)。

默认关闭，不影响现有行为：

```dotenv
MCP_ENABLED=false
MCP_URL=http://127.0.0.1:8765/mcp
MCP_TIMEOUT_SECONDS=5
MCP_FALLBACK=true
```

本地启动：

```bash
# 终端 1：MCP Server
uv run python -m deepfocus.mcp.server

# 终端 2：把后端切到 MCP 模式
$env:MCP_ENABLED="true"
$env:MCP_URL="http://127.0.0.1:8765/mcp"
uv run python run.py
```

安全边界：

- 工具参数里没有 `user_id` / `space_id`；
- 身份来自后端签发的短期 MCP JWT；
- 只读 scope：`notes:read` / `plans:read` / `stats:read`；
- 不暴露写/删/计划保存工具，写操作仍走本地确认卡；
- MCP 超时/断开且 `MCP_FALLBACK=true` 时回退本地 ToolBox。

Docker：

```bash
docker compose up -d mcp
MCP_ENABLED=true docker compose up -d app
```

---

## 快速开始

### 前置

- Python **3.12+**
- [uv](https://docs.astral.sh/uv/)
- Node.js **20+**
- Docker（起 Postgres，或用完整 compose）

### 1. 起数据库

```bash
git clone https://github.com/Daylight-1/deepfocus.git
cd deepfocus
docker compose up -d postgres
```

> `docker-compose.yml` 里的账号密码是**本地开发默认值**，不要直接用于生产。

### 2. 配置

```bash
cp .env.example .env
```

最少要改：

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | 本地 Python 连库：`postgresql+asyncpg://lguser:lgpass123@localhost:5432/deepfocus` |
| `LLM_API_KEY` | 你的模型 Key |
| `LLM_BASE_URL` | OpenAI-compatible endpoint |
| `LLM_MODEL` | 对话/Agent 模型 |
| `JWT_SECRET` | 随机 64 位 hex，别用示例值 |
| `RAG_EMBEDDING_MODEL` | 例如 `text-embedding-v4` |

首次本地使用可以临时打开注册：

```dotenv
ALLOW_SIGNUP=true
```

注册完建议改回 `false`。

### 3. 后端

```bash
uv sync --group dev
uv run alembic upgrade head
uv run python run.py
```

- API 文档：`http://127.0.0.1:8000/docs`
- 健康检查：`http://127.0.0.1:8000/api/v1/health`

### 4. 前端

```bash
cd web
npm install
npm run dev
```

打开 `http://127.0.0.1:5173`。

### 5. 容器方式（可选）

```bash
# Dockerfile 会 COPY web/dist，所以先构建前端
cd web && npm install && npm run build && cd ..

docker compose up -d --build
```

说明：

- `app` 容器监听 `8000`；本地 `run.py` 也占 8000 时要先停一个；
- 容器内 `DATABASE_URL` 由 compose 指向 `postgres` 服务；
- `.env` 以只读方式挂进容器，**不要打进镜像**；
- 镜像构建也在 CI 的 `docker` job 里验证。

### 自动推镜像到 GHCR

不需要 Docker Hub；打 `v*` tag 时由 GitHub Actions 自动推送：

```bash
git tag v0.1.0
git push origin v0.1.0
```

产物：

```text
ghcr.io/daylight-1/deepfocus:v0.1.0
ghcr.io/daylight-1/deepfocus:latest
```

镜像默认 private；在 GitHub 的 Packages 页面可以改成 public。首次推送需要仓库的
`GITHUB_TOKEN` 有 `packages: write`（workflow 已声明）。

---

## 常用命令

| 命令 | 作用 |
|---|---|
| `uv run pytest -q` | 228 条单测 |
| `uv run python scripts/precheck/check_graph_shape.py` | Agent 图结构检查 |
| `uv run alembic upgrade head` | 数据库迁移 |
| `cd web && npm run build` | 前端构建 |
| `cd web; $env:PLAYWRIGHT_CHANNEL='chrome'; npm run test:e2e` | Playwright 冒烟（PowerShell，需后端 + `.env`） |
| `uv run python scripts/gc_checkpoints.py` | 清理孤儿 checkpoint |
| `uv run python scripts/set_password.py <user>` | 给已有账号重设密码 |

---

## 测试与 CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) 在 push / PR 时跑：

1. **backend**：起 `pgvector/pgvector:pg16` → 装依赖 → 迁移 → pytest → 图检查；
2. **frontend**：Node 20 → `npm install` → `npm run build`；
3. **docker**：下载前端产物 → `docker build` 验证镜像。

镜像发布是独立 workflow：[`.github/workflows/publish.yml`](.github/workflows/publish.yml)，只在 `v*` tag 时构建前端并推 GHCR。这样 main 的 CI 不会因为一个 `if` 跳过的 publish job 变成 pending。

**CI 不跑真实 LLM 评测**：需要 Key、会产生费用，也会随模型波动；评测单独在本地跑，见 [`eval/agent/README.md`](eval/agent/README.md)。

**Playwright E2E 目前本地跑**：`cd web; $env:PLAYWRIGHT_CHANNEL='chrome'; npm run test:e2e`（bash 用 `PLAYWRIGHT_CHANNEL=chrome npm run test:e2e`），会新建临时空间、发一个写笔记任务、确认、验收到 done，然后删空间。CI 暂未接，因为它依赖真实 LLM Key。

---

## 评测

Agent 评测分四套，避免“只报一个总数”：

| 套件 | 题量 | 测什么 |
|---|---:|---|
| `full` | 40 | 回归 + 基础能力（golden / regression / challenge） |
| `v2` | 18 | 干扰、冲突、多跳、注入、约束规划、长多轮 |
| `fault` | 2 | 工具故障注入，看会不会硬编 |
| `personal` | 30 | 真实笔记：单点 / 改写 / 多跳 / 超范围 / 状态 |

当前基线（2026-12-05，单次基线；历史对比与失败清单见 [`eval/BASELINE.md`](eval/BASELINE.md)）：

| 套件 | 基线结果 | 平均延迟 | LLM 裁判均分 |
|---|---:|---:|---:|
| `full` | **40/40（100%）** | 10.3 s | 8.94 |
| `v2` | **18/18（100%）** | 22.6 s | 9.0 |
| `fault` | **2/2（100%）** | 20.7 s | 9.0 |
| `personal` | **23/30（76.7%）** | 12.0 s | 7.73 |

> **口径**：`full` / `v2` / `fault` 是确定性断言（该调哪个工具、该不该弹确认卡、该不该拒答）；
> `personal` 用 LLM 裁判按"要点覆盖 / 是否编造"打分，是唯一反映真实可用性的数字。
> `personal` 7 条失败里：**2 条是基线过期**（s01/s02 写死旧库数字）、**2 条真问题**（p09 该查没查、
> q02 该弹确认卡没弹）、3 条内容不足 —— 逐条列在 [`eval/BASELINE.md`](eval/BASELINE.md)。
> 那里还记了三个可复述的失败故事（评测跑在空空间导致 3/30、跨片段推断幻觉、十轮漏约束）及修法。
> 另见 [`eval/agent/README.md`](eval/agent/README.md)、[`eval/agent/PERSONAL.md`](eval/agent/PERSONAL.md)。
>
> ⚠️ **结果文件不入库**：`eval/**/results/` 里的 jsonl/csv 含真实笔记的片段、路径和模型原文，
> 已在 `.gitignore` 中排除；仓库里只保留这份可公开的指标摘要。要复现请按上面的命令本地跑。

---

## 目录结构

```text
deepfocus/
├── src/deepfocus/
│   ├── api/              # FastAPI 路由：auth / conversations / documents / plans / quiz ...
│   ├── agent/            # LangGraph 图、节点、工具 schema、prompts、middleware
│   ├── services/         # 业务服务 + Agent 工具箱实现
│   ├── repositories/     # 数据访问
│   ├── models/           # SQLAlchemy 模型
│   ├── schemas/          # Pydantic 合同
│   └── core/             # 配置 / DB / 日志 / 异常 / 安全
├── migrations/           # Alembic
├── tests/                # pytest
├── eval/agent/           # Agent 评测 harness / 数据集 / 结果
├── skills/               # 技能资产（<名字>/SKILL.md）
├── web/                  # Vue 3 + Vite
├── docs/                 # API / ARCH / AGENT / SKILL / RAG 设计文档
├── scripts/              # 运维 / 检查 / 图导出
├── Dockerfile
└── docker-compose.yml
```

---

## 设计取舍

- **一个数据库先够用**：业务数据、向量、checkpoint 都放 Postgres，减少本地/早期环境的组件数。
- **确认卡优先于“全自动”**：写操作不可逆，先让人点头；Agent 的自主性不等于无约束。
- **评测与产品代码分离**：`eval/agent/` 是实验室，不混进业务服务。
- **程序优先于裁判**：工具是否调用、计划是否落库、引用是否存在，先程序判；LLM 只判“答得好不好”。
- **失败要能解释**：`ok/empty/degraded/denied` 四态，前端和模型都能区分“没有”“查不了”“越权”。
- **记忆可主动，但不能静默**：可以记长期偏好/决定，但写入后要告诉用户“记了什么、在哪、可删”。

---

## 已知限制

- 单实例、单 worker 为主；没有任务队列/水平扩展；
- 上传解析仍在请求内完成，大文件会占住请求（异步状态机是下一步）；
- CI 覆盖单测/迁移/图检查/前端构建/镜像构建，但没有浏览器 E2E；
- Agent 评测需要真实 LLM，未放进 CI；裁判只做了小样本人工校准；
- `eval/agent/datasets/personal-*.jsonl` 依赖本地笔记 doc id，换库要重新映射；
- RAG 旧评测口径（`eval/rag/`）与当前生成模型不可直接比较；
- 镜像推送到 registry 需要单独配置凭据；CI 在 `v*` tag 时自动推 GHCR，main/PR 只构建不推送。

---

## Roadmap

- [x] TaskSpec（目标 / 约束 / 验收 / 预算）持久化
- [x] Acceptance Gate：收工前自检，不通过不硬交
- [x] 上传异步化 + 状态机（`pending → processing → done/failed` + 失败重试 + 启动恢复）
- [x] Playwright 浏览器冒烟
- [ ] 部署与可观测性补全
- [x] MCP tool server（notes / search / plan）+ MCP client
- [x] MCP-only 工具动态执行（`get_note_metadata`）
- [x] Skill 包：`study-plan`（`SKILL.md` + 工具白名单 + 加载/生效链）
- [x] Skill 包：`mistake-review`（错题聚类 → 重练顺序；配套新工具 `review_mistakes`）
- [x] 错题按知识点聚类 + 重练顺序（`review_mistakes`，确定性算法，非 LLM 聚类）
- [x] 多智能体最小版：planner → executor → reviewer（`AGENT_MULTI_AGENT_ENABLED` 默认关；打回最多 1 轮）
- [ ] 子图：research / quiz 独立编译

---

## 文档

- [架构](docs/ARCH.md)
- [MCP 工具层](docs/MCP.md)
- [API](docs/API.md)
- [Agent 设计](docs/AGENT.md)
- [技能（Skill）](docs/SKILL.md)
- [Agent 评测](eval/agent/README.md)
- [真实笔记评测](eval/agent/PERSONAL.md)

---

> 这个项目仍在迭代中；README 里的数字都带口径，不把“单次最好结果”当结论。