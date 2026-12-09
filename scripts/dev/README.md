# scripts/dev —— 开发期小工具

这些脚本**不参与运行时**，只在开发/验收时手动跑。放这里是为了不散落在仓库根或 `backups/`，
也让"某个脚本是干什么的"有地方写。

| 脚本 | 作用 | 典型用法 |
|---|---|---|
| `seed_mistakes.py` | 往某个空间灌演示用的错题（`df_mistake`），用来验证错题聚类/重练顺序 | `.venv\Scripts\python.exe scripts\dev\seed_mistakes.py --space 40 --count 5` |
| `set_env.py` | 改 `.env` 里的某个键并回显新值（改功能开关时不用手改文件） | `.venv\Scripts\python.exe scripts\dev\set_env.py AGENT_MULTI_AGENT_ENABLED true` |
| `sse_probe.py` | 直接打 `/conversations/{id}/messages`，把 SSE 原始事件落到 `backups/sse_<id>.txt` 并打印 thought/delta 摘要 —— 排查"前端没收到某类事件"时最快 | `.venv\Scripts\python.exe scripts\dev\sse_probe.py 3138 "帮我总结错题里的重点"` |

前置：后端在 `127.0.0.1:8000`，`backups/.token` 里有登录 token（`sse_probe.py` 会读它）。

## 前端截图回归（在 `web/.screenshots/`，被 .gitignore 忽略）

`web/.screenshots/` 只保留 4 个可复用的 Playwright 脚本，其余一次性探针用完即删。

| 脚本 | 用途 |
|---|---|
| `shot_today.mjs` | 今日页：表盘三态（空闲 / 半程弧 / 暗色） |
| `shot_sidebar.mjs` | 侧栏层级：科目组 vs 对话项、暗/浅两套选中态 |
| `shot_palette.mjs` | 搜索面板：打开、搜对话、搜资料 |
| `shot_subj.mjs` | 科目胶囊三态（未选中 / hover / 选中） |

跑法（脚本全部用 `page.route` mock 接口，不依赖后端）：

```powershell
cd web
node node_modules\vite\bin\vite.js preview --port 4173 --host 127.0.0.1   # 另开一个窗口
set PLAYWRIGHT_CHANNEL=chrome
node .screenshots\shot_today.mjs
```

截图落到同目录，用来看"改完颜色/层级对不对"。**不要提交到仓库**（`.screenshots/` 已在 .gitignore）。