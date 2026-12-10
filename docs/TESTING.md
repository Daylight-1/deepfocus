# 测试与 CI

从"改一行代码到确认没弄坏"要跑的东西，都在这份文件里。README 只留一句摘要。

## 本地跑什么

```powershell
.\.venv\Scripts\python.exe -m pytest -q      # 343 条单测（2026-12-10）
```

单测分三层，都在 `tests/unit/`：

- **纯函数**：优先级计算、状态机流转、技能解析、验收断言 —— 不连库、不调模型；
- **节点级**：用假 toolbox 和假模型跑单个节点（`accept` / `after_tools` / `reviewer`），钉住分支；
- **图级**：`InMemorySaver` + stub 模型跑整条图（打回、验收失败、预算闸、settle 收尾）。

假模型是怎么做的：`tests/unit/test_multi_agent.py` 里的 `StubModel` 用队列喂结构化输出，
`with_structured_output` 走同一个队列，所以"模型返回什么"完全可控，不花额度也不抖动。

## 四个架构门禁

`scripts/precheck/` 下这四个脚本都能单独跑，也都进了 CI：

| 脚本 | 钉住什么 | 断言数 |
|---|---|---:|
| `check_graph_nodes.py` | 图的节点集合（9）、静态边（2）、planner/reviewer 必须在图中 | 5 |
| `check_counts.py` | 工具 16、技能 2、节点 9，且工具名与文档一致 | 4 |
| `check_graph_shape.py` | 框架语义：`Command` 路由、`interrupt` 行为、预算闸、`sources` 先到等 | 16 |
| `check_skills.py` | `SKILL.md` 解析/校验/白名单/坏技能报错 | 14 |

**为什么要有 `check_counts`**：文档里的数字会漂 —— 这一轮就发现 8 处写"8 节点"（实际 9）、
5 处写"15 个工具"（实际 16）。把数字变成断言之后，改代码忘了改文档会直接红。

## CI 三个 job

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) 在 push / PR 时跑：

1. **backend**：起 `pgvector/pgvector:pg16` → `uv sync --frozen` → `alembic upgrade head` →
   `pytest` → `check_graph_shape` → `check_graph_nodes` → `check_counts`；
2. **frontend**：Node 20 → `npm install` → `npm run build` → 上传 `web/dist`；
3. **docker**：下载前端产物 → `docker build` 验证镜像能构建。

镜像发布是另一条 workflow：[`publish.yml`](../.github/workflows/publish.yml)，只在 `v*` tag 时触发，
先构建前端再 docker build，推 `ghcr.io/daylight-1/deepfocus:<tag>` 和 `:latest`。
这样 main 的 CI 不会因为一个 `if` 跳过的 publish job 变成 pending。

## CI 里刻意不做的事

| 不做 | 原因 |
|---|---|
| **Agent 评测（full / v2 / personal / fault）** | 要真实 LLM Key、花钱、随模型版本波动；评测单独在本地跑，结果归档见 [`../eval/BASELINE.md`](../eval/BASELINE.md) |
| **Playwright E2E** | 需要真后端 + 真模型；目前本地跑（见下） |
| **依赖漏洞扫描** | 单人项目，`uv lock` + Dependabot 提醒够用 |

## Playwright E2E（本地）

```powershell
cd web
$env:PLAYWRIGHT_CHANNEL='chrome'
npm run test:e2e
```

`web/e2e/` 下两份：`smoke.spec.js`（登录 → 发一条写笔记任务 → 确认卡 → 验收到 done → 删空间）和
`skills.spec.js`（`/` 技能菜单 → 选 `study-plan` → 发消息 → 检查 skill 事件）。
跑之前后端要在 8000、`.env` 要配好真 Key。

## 一个被踩过的坑

`pytest` 的 `--basetemp` 别写进 `pyproject.toml`：本地有 `.pytest_cache/` 所以能跑，
CI 是干净 checkout、父目录不存在，pytest 建 basetemp 时直接 `FileNotFoundError`，
所有用 `tmp_path` 的测试全挂（2026-12-09 实际红过一次）。临时目录交给系统 temp，
仓库根可能出现的 `pytest-of-<user>/` 已在 `.gitignore`。