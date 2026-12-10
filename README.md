# DeepFocus

> 把学习笔记变成可检索、可执行、可验收的个人学习 Agent。

[![CI](https://github.com/Daylight-1/deepfocus/actions/workflows/ci.yml/badge.svg)](https://github.com/Daylight-1/deepfocus/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.162-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1C3C3C)
![Vue](https://img.shields.io/badge/Vue-3.5-42B883?logo=vue.js&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)

<img src="docs/agent-graph.png" width="720" alt="Agent 图：9 个节点、2 条静态边">

我的笔记散在 81 个 markdown 文件里。想查一个概念，得先回忆它写在哪篇；想让 AI 帮我排复习计划，
它会编出我根本没写过的章节。DeepFocus 是把这件事做完整的尝试：在笔记里找依据、排计划、出题、
记错题、维护记忆，写操作前停下来等我确认。

## 简介

它和"把文件丢给模型问答"的差别主要在三个地方。

先说检索。以前每轮都先检索一遍，连"你好"也要花 330ms 查资料。现在检索是 16 个工具里的一个，
模型自己决定查不查、查几次。代价是它偶尔犯懒 —— 评测里有一条 `p09` 就是"该查却没查"，
我留着没改，因为改成"必查"会退回旧体验。

写操作也是同理：存计划、写笔记、删东西，都在工具里 `interrupt` 停住，等我在卡片上点确认。
不是"提示词请求模型别乱写"—— 图停在那儿，**Agent 工具**这条路没有第二个写入口
（REST 接口的直接写入是另一个入口，本来就不经过模型）。

长任务还有一层合同。复杂请求先落一份 TaskSpec（目标/约束/交付物/预算），执行时按 Todo 推进，
收工前 `accept` 按合同逐条验收。不通过修一次，再不过就走兜底话术，而不是硬编一个看起来完整的答案。

|  | 普通 RAG 问答 | DeepFocus |
|---|---|---|
| 数据 | 文档 → 检索 → 回答 | 笔记 + 计划 + 打卡 + 错题 + 记忆 |
| 动作 | 只读 | 可写，但必须过确认卡 |
| 状态 | 一次会话 | `thread_id` + Postgres checkpointer，断了能接 |
| 质量 | 看回答像不像 | 程序断言 + LLM 裁判 + 真实笔记基线 |

图和每个节点的取舍在 [`docs/AGENT.md`](docs/AGENT.md)，质量证据和失败清单在 [`eval/BASELINE.md`](eval/BASELINE.md)。

---

## 功能特性

- 导入笔记（Markdown / PDF / DOCX / PPTX）建索引，问到具体概念时给回引用角标
- 说一句"这周帮我排物理的复习计划"，它先查打卡和笔记章节，再把 7 天计划拿给我确认
- 出题（单选 / 多选 / 判断 / 填空 / 简答 / 计算），答错进错题本，按知识点聚类告诉你先练哪个
- `/study-plan`、`/mistake-review` 两个技能：一段指令 + 一份工具白名单，输入框打 `/` 触发
- 跨会话记忆分全局 / 空间 / 会话三层，写完告诉我记了什么、在哪、可以删

## 技术栈

后端 FastAPI + Pydantic v2；图用 LangGraph，checkpoint 落 Postgres；检索是 pgvector + 混合检索 + rerank + 按节回填。
数据层 PostgreSQL 16 + SQLAlchemy async + Alembic；前端 Vue 3 + Vite，SSE 走 fetch 流。
测试 `pytest` **343 条**（2026-12-10 本机 `--collect-only` 计数），CI 跑后端测试、迁移、两个图检查、前端构建和镜像构建。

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

最少要改这六项：

```dotenv
DATABASE_URL=postgresql+asyncpg://lguser:lgpass123@localhost:5432/deepfocus
LLM_API_KEY=你的模型 Key
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1   # 任意 OpenAI 兼容端点都行
LLM_MODEL=qwen3.7-max
JWT_SECRET=随机 64 位 hex，别用示例值
RAG_EMBEDDING_MODEL=text-embedding-v4
```

首次本地使用可以临时打开注册（单租户自用阶段默认关）：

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

## 部署

容器方式是先构建前端（Dockerfile 会 `COPY web/dist`），再 `docker compose up -d --build`；
推 `v*` tag 会自动构建并推送 `ghcr.io/daylight-1/deepfocus`。

运维命令（清理孤儿 checkpoint、重设密码、备份、已知边界）都收在 [`docs/OPS.md`](docs/OPS.md)，
首页不铺开。

---

## 架构

```mermaid
flowchart LR
    UI["Vue 3 + Vite"] -->|REST / SSE| API["FastAPI"]
    API --> Auth["JWT + space / subject"]
    API --> RAG["RAG pipeline"]
    API --> Agent["LangGraph Agent"]

    RAG --> PG[("PostgreSQL + pgvector")]
    Agent --> Tools["16 tools"]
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

---

### MCP 只读工具层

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

## 常用命令

| 命令 | 作用 |
|---|---|
| `uv run pytest -q` | 343 条单测（2026-12-10） |
| `uv run python scripts/precheck/check_graph_nodes.py` | 图节点集合（9 节点 / 2 条静态边） |
| `uv run python scripts/precheck/check_counts.py` | 工具 / 技能 / 节点计数（16 / 2 / 9） |
| `uv run python scripts/precheck/check_graph_shape.py` | 框架语义 16 条（Command 路由、interrupt、预算闸） |
| `uv run alembic upgrade head` | 数据库迁移 |
| `cd web && npm run build` | 前端构建 |
| `cd web; $env:PLAYWRIGHT_CHANNEL='chrome'; npm run test:e2e` | Playwright 冒烟（PowerShell，需后端 + `.env`） |

---

## 项目结构

```text
src/deepfocus/agent/     # 图、节点、工具 schema、prompts（不碰数据库）
src/deepfocus/services/  # 业务服务 + Agent 工具箱（唯一碰库的一层）
src/deepfocus/{api,repositories,models,schemas,core}/
web/  eval/  skills/  migrations/  scripts/
```

分层规则只有一条：`agent/` 不许 import sqlalchemy，工具要用数据库就拿别人传进来的 session 工厂。
完整的目录说明和每层职责见 [`docs/ARCH.md`](docs/ARCH.md)。

---

## 测试与 CI

`pytest` 343 条（2026-12-10），分纯函数 / 节点级 / 图级三层；另有四个架构门禁脚本
（节点 9、工具 16、框架语义 16 条、技能 14 条）全部进 CI。CI 三个 job：后端测试 + 迁移、前端构建、镜像构建。

**CI 刻意不跑**真实 LLM 评测和 Playwright（都要真 Key、会波动），它们在本地跑。
细节、E2E 跑法、以及一次真实的 `--basetemp` 踩坑记录见 [`docs/TESTING.md`](docs/TESTING.md)。

---

## 评测

Agent 评测分四套，避免“只报一个总数”：

| 套件 | 题量 | 测什么 |
|---|---:|---|
| `full` | 40 | 回归 + 基础能力（golden / regression / challenge） |
| `v2` | 18 | 干扰、冲突、多跳、注入、约束规划、长多轮 |
| `fault` | 2 | 工具故障注入，看会不会硬编 |
| `personal` | 30 | 真实笔记：单点 / 改写 / 多跳 / 超范围 / 状态 |

当前基线是 **2026-12-05 的单次结果**，不是多次取平均。**注意**：之后裁判提示词调整过，完整重跑还没做，所以这组数字应读作「那一版代码 + 那一版裁判」的快照，不是稳定表现。历史对比与失败清单见 [`eval/BASELINE.md`](eval/BASELINE.md)：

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

## 设计说明

- 所有数据（业务、向量、图 checkpoint）都放 Postgres：早期少一个组件比多一个组件省事。
- 验收先用程序判 —— 工具调没调、计划落没落库、引用存不存在，这些不需要模型来评；
  LLM 只判"答得好不好"，判不了的（比如"这段原文能不能支撑这句话"）就标成人工抽查。
- 工具返回分成 `ok / empty / degraded / denied` 四态：让模型和前端都能区分"没有""查不了""越权"，
  不然它只会笼统说一句"无法回答"。
- 记忆可以主动写，但写完要告诉用户记了什么、在哪、能删。

---

## 已知限制

- **单实例、单 worker 假设**：上传后的解析/向量化跑在进程内队列里，多 worker 部署会对同一篇重复处理
  （代码里有注释说明；生产化需要 `FOR UPDATE SKIP LOCKED` 或外部队列）；
- **没有限流/配额**：单人自用够，多用户场景下单个账号就能把模型额度打满；
- **没有软删除**：删资料是硬删（处理中的会被明确拒绝），误删只能重新上传；
- **技能不能带脚本**：`SKILL.md` 只能注入指令 + 收窄工具白名单，复杂技能（导出/批处理）还不支持；
- CI 跑单测/迁移/图检查/前端构建/镜像构建；**浏览器 E2E 只在本地跑**（要先起前后端），未进 CI；
- Agent 评测需要真实 LLM，**不进 CI**；裁判只做了小样本人工校准；
- `eval/agent/datasets/personal-*.jsonl` 依赖本地笔记 doc id，换库要重新映射；
- RAG 旧评测口径（`eval/rag/`）与当前生成模型不可直接比较；
- 评测的三个"可靠性"指标还没成型：片段完整性、回答支撑度、连贯性（`docs/RAG_EVAL.md` 有说明）。

---

## Roadmap

- [x] TaskSpec（目标 / 约束 / 验收 / 预算）持久化
- [x] Acceptance Gate：收工前自检，不通过不硬交
- [x] 上传异步化 + 状态机（`pending → processing → done/failed` + 失败重试 + 启动恢复）
- [x] Playwright 浏览器冒烟
- [ ] 生产化：多 worker 队列（`FOR UPDATE SKIP LOCKED`）、per-user 限流、失败告警
- [x] MCP tool server（notes / search / plan）+ MCP client
- [x] MCP-only 工具动态执行（`get_note_metadata`）
- [x] Skill 包：`study-plan`（`SKILL.md` + 工具白名单 + 加载/生效链）
- [x] Skill 包：`mistake-review`（错题聚类 → 重练顺序；配套新工具 `review_mistakes`）
- [x] 错题按知识点聚类 + 重练顺序（`review_mistakes`，确定性算法，非 LLM 聚类）
- [x] 多智能体最小版：planner → executor → reviewer（`AGENT_MULTI_AGENT_ENABLED` 默认关；打回最多 1 轮）
- [x] 子图：quiz 独立编译（`agent/subgraphs/quiz/`，由 `question_service` 调用，不注册进主图）
- [ ] 子图：research（多轮检索 + 归纳）独立编译

---

## 文档

- [Agent 设计](docs/AGENT.md)：9 节点图、每个节点为什么这么切、运行控制在做什么
- [架构总览](docs/ARCH.md)：分层、数据模型、关键流程、目录职责
- [测试与 CI](docs/TESTING.md)：测试三层、四个门禁、CI 三个 job、E2E 跑法
- [评测基线](eval/BASELINE.md)：当前四份结果、与上一版对比、7 条失败分类
- [评测方法](eval/agent/README.md) / [真实笔记评测](eval/agent/PERSONAL.md)
- [RAG 评测](docs/RAG_EVAL.md) / [切分参数](docs/RAG_CHUNKING.md)
- [MCP 工具层](docs/MCP.md)
- [API](docs/API.md)
- [技能（SKILL.md 格式）](docs/SKILL.md)
- [部署与运维](docs/OPS.md)

---

> 这个项目仍在迭代中；README 里的数字都带口径，不把“单次最好结果”当结论。
## License

个人项目，未指定开源协议；要复用代码请先开 issue 说一声。

---

