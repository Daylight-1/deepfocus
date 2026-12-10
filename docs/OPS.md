# 部署与运维

README 面向"这个项目是什么、能不能跑起来"；这份文件面向"怎么把它长期跑住"。两件事分开写，
省得首页一开始就堆命令。

## 部署

### 容器方式

Dockerfile 会 `COPY web/dist`，所以先构建前端，再起 compose：

```bash
cd web && npm install && npm run build && cd ..
docker compose up -d --build
```

compose 里定义三个服务：`postgres`（pgvector/pg16）、`app`（后端 + 静态前端）、`mcp`（只读 MCP server）。
`.env` 以只读方式挂进容器，不打进镜像。

### 镜像推送到 GHCR

推 `v*` tag 会触发 `.github/workflows/publish.yml`：构建前端 → docker build → 推
`ghcr.io/daylight-1/deepfocus:<tag>` 和 `:latest`。main 分支只跑 CI，不推送镜像。

```bash
git tag -a v0.3.1 -m "..." && git push origin v0.3.1
docker pull ghcr.io/daylight-1/deepfocus:v0.3.1
```

## 运维命令

| 命令 | 作用 |
|---|---|
| `uv run python scripts/gc_checkpoints.py` | 清理孤儿 checkpoint 线程（删会话/空间后残留的） |
| `uv run python scripts/set_password.py <user>` | 给已有账号重设密码（密码从 stdin 或 `DF_PASSWORD` 读） |
| `uv run alembic upgrade head` | 数据库迁移 |
| `uv run python scripts/dev/sse_probe.py <conv_id> "<消息>"` | 抓一条消息的 SSE 原始事件，排查"前端没收到某类事件" |
| `uv run python scripts/dev/record_demo.py 40 approve` | 录一条完整链路（建会话→发消息→点确认→查库） |
| `uv run python scripts/metrics.py` | 导出检索/工具调用的 P50/P95 |

## 备份与恢复

`backups/`（gitignore）里放手工 SQL 备份；没有自动化定时备份，也**没有做软删除** ——
删资料是硬删（处理中的会被明确拒绝）。要长期用，建议自己加 cron 跑 `pg_dump`：

```bash
docker exec deepfocus-pg pg_dump -U lguser deepfocus | gzip > backups/deepfocus-$(date +%F).sql.gz
```

## 已知的运维边界

- **单实例假设**：上传队列在进程内，多 worker 会对同一篇重复处理；生产化需要
  `FOR UPDATE SKIP LOCKED` 或外部队列。
- **没有限流**：单人自用够；给别人开账号前先加 per-user 配额。
- **观测**：`df_trace` 表 + 运维页能看 P50/P95；LangSmith 是可选的，配额满了只影响追踪不影响功能。
- **系统代理**：本机若开着 Clash 之类（`127.0.0.1:7897`），LangChain 的 httpx 会走代理，
  导致 `openai.APIConnectionError`。跑之前设 `NO_PROXY=dashscope.aliyuncs.com,.aliyuncs.com`。