# DeepFocus · MCP 工具层

> 版本：2026-12-05  
> 目标：把「笔记 / 计划 / 统计」这些只读能力从 Agent 进程里拆出来，变成独立、可发现、可治理的 MCP 工具服务。

![MCP 拓扑](images/mcp-architecture.svg)

## 1. 为什么做

DeepFocus 原来的工具是直接注册在 LangChain `ALL_TOOLS` 里的：

```text
Agent → @tool 函数 → ToolBox → PostgreSQL
```

这有几个问题：

- 工具实现和 Agent 同进程，不能单独部署/重启；
- 模型参数里一旦出现 `user_id` / `space_id`，就有越权风险；
- 新增工具要改 Agent 代码；
- 第三方工具没有统一接入方式；
- 工具故障会拖垮整轮对话。

MCP 层把读工具拆成：

```text
Agent → McpToolBox → MCP Server → PostgreSQL
                  └→ 本地 ToolBox（fallback）
```

**MCP 不提升模型智力**，它解决的是工具接入标准化、隔离、发现和治理。

## 2. 拓扑

![MCP 请求流程](images/mcp-request-flow.svg)

图里对应：

| 组件 | 文件 | 职责 |
|---|---|---|
| MCP Server | `src/deepfocus/mcp/server.py` | FastMCP + `/mcp` |
| 身份中间件 | `src/deepfocus/mcp/auth.py` | 校验 MCP JWT / scope |
| 工具实现 | `src/deepfocus/mcp/tools.py` | 5 个只读工具 |
| 客户端代理 | `src/deepfocus/services/agent/toolbox/mcp.py` | `McpToolBox` / proxy tools |
| 动态图 | `src/deepfocus/agent/graph.py` | `build_graph(checkpoint, tools)` |
| 图缓存 | `src/deepfocus/agent/runtime.py` | `Runtime.graph_for(tools)` |

## 3. 工具清单

只读，5 个：

| 工具 | 作用 | scope |
|---|---|---|
| `search_notes` | 在当前空间检索笔记片段 | `notes:read` |
| `read_note` | 按标题读笔记全文 | `notes:read` |
| `list_plans` | 查看最近计划 | `plans:read` |
| `get_study_stats` | 查看最近打卡聚合 | `stats:read` |
| `get_note_metadata` | 按标题返回元数据（MCP-only） | `notes:read` |

`get_note_metadata` 本地 `ALL_TOOLS` 没有，专门用来验证动态发现和动态执行。

**不暴露**：

```text
write_note
delete_note
save_plan
delete_plan
create_questions
remember_*
```

写操作继续走本地 ToolBox 和确认卡。

## 4. 动态发现

```mermaid
sequenceDiagram
    participant A as Agent
    participant M as MCP Client
    participant S as MCP Server
    participant L as LLM

    A->>M: tools/list
    M->>S: JSON-RPC tools/list
    S-->>M: name + description + inputSchema
    M-->>A: ToolSpec[]
    A->>A: 生成 LangChain proxy tools
    A->>A: 合并本地工具
    A->>L: 工具目录（name/args/description）
    L-->>A: ActionStep(tool, args)
    A->>M: tools/call
    M->>S: JSON-RPC tools/call
    S-->>M: JSON result
    M-->>A: ToolMessage
```

关键点：

- 模型**不直接连 MCP Server**；
- 模型看到的仍然是工具目录；
- 目录来自 `tools/list`，不是代码里手写的；
- 执行时 proxy tool 从 `runtime.context` 取当前 token。

## 5. 动态执行

`get_note_metadata` 是 MCP-only 工具，执行链：

```text
ActionStep(tool="get_note_metadata")
  → ToolNode（动态工具集）
  → @tool proxy
  → runtime.context.toolbox.call_tool("get_note_metadata", args)
  → McpToolBox._call
  → MCP Server get_note_metadata
  → PostgreSQL
```

`chat_model` 会用当前 `ctx.tools` 校验工具名；模型编出不存在的工具时走 fallback，不会静默执行。

## 6. 身份：MCP JWT

浏览器 access token 和 MCP token 是两种东西：

| | 浏览器 access token | MCP context token |
|---|---|---|
| audience | Web | `deepfocus-mcp` |
| 有效期 | 120 分钟 | 5 分钟 |
| scope | 用户全部权限 | 只读 scope |
| 用途 | 登录态 | 工具调用的用户/空间上下文 |

payload：

```json
{
  "sub": "1",
  "space_id": 9,
  "aud": "deepfocus-mcp",
  "scope": ["notes:read", "plans:read", "stats:read"],
  "exp": 1760000000
}
```

MCP Server 只信任签名：

- 无 token → 401；
- scope 不足 → 403/工具拒绝；
- 模型参数里没有 `user_id` / `space_id`。

## 7. Title resolver

笔记 `source_name` 可能是：

```text
Agent/知识点章节/15_TodoList（任务规划）.md
```

`read_note` / `note_meta` / `get_note_metadata` 支持：

```text
完整路径
15_TodoList（任务规划）.md
15_TodoList（任务规划）
```

匹配顺序：

1. 精确 source；
2. basename；
3. 唯一路径后缀；
4. 多篇同名 → 返回候选，要求写完整路径。

## 8. Fallback

```text
MCP 正常 → MCP 结果
MCP 超时/断开 + MCP_FALLBACK=true → 本地 ToolBox
MCP 401/403 → 不静默回退（权限问题要暴露）
MCP-only 工具 + MCP 挂了 → degraded，不硬编
```

## 9. 配置

```dotenv
MCP_ENABLED=false
MCP_URL=http://127.0.0.1:8765/mcp
MCP_TIMEOUT_SECONDS=5
MCP_FALLBACK=true
```

- `MCP_URL` 不写死在代码里；
- 本地：`127.0.0.1:8765`
- Docker：`http://mcp:8765/mcp`
- 缺少 URL 时回退本地并告警。

## 10. 启动

```bash
# 本地 MCP Server
uv run python -m deepfocus.mcp.server

# 本地 API（MCP 模式）
$env:MCP_ENABLED="true"
$env:MCP_URL="http://127.0.0.1:8765/mcp"
uv run python run.py
```

Docker：

```bash
docker compose up -d mcp
MCP_ENABLED=true docker compose up -d app
```

## 11. 测试

- `tests/unit/test_mcp_auth.py`：JWT / scope / tamper；
- `tests/unit/test_mcp_server.py`：只读工具白名单；
- `tests/unit/test_mcp_toolbox.py`：代理 / fallback / degraded；
- `tests/unit/test_mcp_proxy.py`：spec → LangChain proxy；
- `tests/unit/test_mcp_catalog.py`：MCP 目录渲染；
- `tests/unit/test_note_title_resolver.py`：短标题 / basename / 歧义。

当前：**242 passed + 1 xfailed**。

## 12. 已知限制

- 动态图按工具 schema 缓存，工具 schema 变化需要新 key；
- MCP-only 工具需要 proxy 执行，不能直接复用本地同名 `@tool`；
- 还没有把 Playwright / 真实 LLM 的 MCP 场景放进 CI；
- 标题歧义只返回候选，不做自动选择；
- MCP 写工具故意没有暴露，后续如果要暴露必须先设计确认卡和幂等。

## 13. 相关文档

- [架构说明](ARCH.md)
- [Agent 设计](AGENT.md)
- [接口契约](API.md)
- [Agent 评测](../eval/agent/README.md)