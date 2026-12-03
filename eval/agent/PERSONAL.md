# personal-v2：用真实笔记验证“结合笔记到底有啥用”

> 2026-12-02 23:10。**只读，30 条，3 轮（修正后）**。
> 真实笔记只在本机读取；后端/评测进程都设 `LANGSMITH_TRACING=false`，结果 JSON 不进仓库。

## 一、为什么做这套

v2 里很多题（“F=ma 是什么”“checkpointer 是什么”）**拿掉笔记模型也能答**，
测的是模型常识，不是 RAG/笔记的价值。

personal-v2 只收“**没有你的笔记就答不出来**”的题，并按 5 类拆开：

| 类型 | 数量 | 判什么 |
|---|---|---|
| 单点事实 | 10 | 笔记里的实测数字/版本坑 |
| 改写 | 5 | 不共享原词，检索能不能扛住换说法 |
| 多跳 | 5 | 两篇笔记放一起综合 |
| 超范围 | 5 | 笔记里没有，必须拒答/不编 |
| 个人状态 | 5 | 打卡/计划/笔记数，必须查 DB |

## 二、方法

- 30 条题，来自真实笔记 + 默认空间状态；
- 两种跑法：
  - **with-notes**：默认空间（真实笔记 + 真实打卡/计划）；
  - **no-notes**：空空间（`评测空间-空`，0 篇笔记、0 条打卡）；
- 同一套题、同一个模型、同一个 judge；
- judge 通过 `source_doc_ids` 现场拉笔记全文，仓库里**只存 id，不存正文**；
- 新增程序检查：
  - `sources`：回答必须带正确笔记来源（`expect_sources_any`）；
  - `abstain`：超范围题必须出现“没有/没写/查不到”等拒答词；
- 只读：禁止 `write_note/delete_note/save_plan/delete_plan/remember_*`，不清理真实空间记忆。

## 三、3 轮结果（最终矩阵）

| 跑法 | 总通过 | 笔记依赖题（20） | 状态题（5） | 超范围（5） |
|---|---|---|---|---|
| **with-notes** | **79/90（87.8%）** | **50/60（83.3%）** | 15/15 | 14/15 |
| **no-notes** | **10/90（11.1%）** | **0/60（0%）** | 2/15 | 8/15 |

单轮：有笔记 26、25、28；空空间 4、3、3。

**笔记依赖题 83.3% vs 0%。** 空空间 10 条 = 8 条超范围 + 2 条状态题（`s04` 用 `list_spaces` 查默认空间）。
修正内容：裁判看全文（之前只看前 600 字）+ 克制 prompt + 只读闸；q01 已修好（3/3）。

### 剩余失败

| case | 3 轮 | 现象 |
|---|---|---|
| `p03-langsmith-no-key` | 0/3 | 编 `LANGSMITH_PROJECT` 归 default、Studio 报警 |
| `p09-env-path` | 1/3 | 期望“不报错” vs 回答“不会报错”；单条复验 2/3 |
| `p13-interrupt-id` | 2/3 | 一轮顺带断言 checkpoint/task 也相同 |
| `m01-compress-cache` | 1/3 | 两篇结合时漏 fraction 核心（profile=None / 128000） |
| `m04-subgraph-persist` | 2/3 | 一次空答案/缺要点 |
| `m05-chunk-upsert` | 2/3 | 编“17 个标题段/2048 再切” |
| `o04-rust` | 2/3 | 一轮拒答措辞/通用知识边界 |

其余 23 条 3/3（含 5 条状态、5 条超范围的大部分、q01/q02/q04 等）。

### p13 / m04 修复过程（历史）

- `p13` 收窄成“只输出一句话，不讨论其他 ID”后，单条复验 3/3；但最终 3 轮又出现 1 次过度断言，最终 **2/3**。
- `m04` 改成单问后，单条复验 3/3；最终 3 轮 **2/3**（一次空答案/缺要点）。
- **单条 3/3 ≠ 稳定**；以上面的最终 3 轮表为准。

**笔记依赖的 60 条：68.3% vs 0%，Δ+68.3pp。**
空空间 11 条通过 = 9 条超范围（本来就该拒答）+ 2 条状态题（`s04` 用 `list_spaces` 直接查默认空间，不依赖当前空间笔记）。

### 有笔记时的 12 条波动项

| case | 3 轮 | 现象 |
|---|---|---|
| `p03-langsmith-no-key` | 1/3 | 多编 `LANGSMITH_PROJECT` 规则/日志 |
| `p05-injection-result` | 2/3 | 偶尔多编攻击对比细节 |
| `p06-milvus-chunks` | 2/3 | 18 对，但多编另一组切分实验/引用 |
| `p07-rrf-compare` | 2/3 | 一轮把 id 对比说错/多编 |
| `p09-env-path` | 0/3 | 结论对，但引用/推广错（把 env 静默推广到 graphs） |
| `p13-interrupt-id` | 1/3 | **真错**：说三次 interrupt ID 不同，资料实测相同 |
| `q01-fraction-paraphrase` | 1/3 | 修复代码截断，没给 `max_input_tokens=128000` |
| `q03-chunk-paraphrase` | 2/3 | 18 对，但多编另一组实验 |
| `q05-env-paraphrase` | 1/3 | 一轮说“不报错”方向对但多编，另两轮判低 |
| `m01-compress-cache` | 1/3 | 两篇笔记结合时引错数字/来源 |
| `m04-subgraph-persist` | 2/3 | 偶尔漏“每次调用状态重置” |
| `m05-chunk-upsert` | 2/3 | 18/自动重算对，但编造“17 个标题段/2048 再切” |

其余 18 条 3/3（含 5 条状态、5 条超范围、8 条单点/改写）。

## 四、怎么跑

```powershell
# 1) 起一个不上报 LangSmith、且只读的后端
$env:PORT="8013"; $env:LANGSMITH_TRACING="false"; $env:EVAL_READ_ONLY="1"
.\.venv\Scripts\python.exe run.py

# 2) 有笔记（personal 现在指向 v2；v1 用 --suite personal1）
$env:LANGSMITH_TRACING="false"
.\.venv\Scripts\python.exe eval\agent\run_eval.py `
  --base-url http://127.0.0.1:8013/api/v1 `
  --suite personal --space-name 默认空间 --no-fixtures --preserve-memory

# 3) 无笔记基线
.\.venv\Scripts\python.exe eval\agent\run_eval.py `
  --base-url http://127.0.0.1:8013/api/v1 `
  --suite personal --space-name 评测空间-空 --no-fixtures --preserve-memory
```

⚠️ 真实空间必须加 `--preserve-memory`，否则 harness 会清空该空间的记忆。

## 五、结论与下一步

- 最终 3 轮：**87.8% vs 11.1%**；笔记依赖题 **83.3% vs 0%**。
- q01 的“截断”确认是**裁判只拿到前 600 字**，不是模型没写完；改成裁判看全文后 3/3 全过。
- p13 已从“额外断言”变成 2/3；m04 2/3（空答案）；p03 0/3（编规则）、p09 1/3（文本检查口径）、m01 1/3（漏 fraction 核心）、m05 2/3（编切分规则）。
- 下一步：修 p03/p09/m01 的 grounding/检查口径，再补动作类 + CI；不要把 87.8% 当“完美”，它仍含 7 条波动。

## 六、隐私

- `personal-v2.jsonl` 只存题面 + `source_doc_ids`，不存笔记正文；
- 结果 JSON 含模型回答（可能引用笔记），已加入 `.gitignore`，不提交；
- 评测时 `LANGSMITH_TRACING=false`，不上传 LangSmith；
- 不写默认空间：无写工具、无计划、无记忆清理。

---

## 附：v1（20 条 × 3 轮）历史数据

| 跑法 | 3 轮合计 | 单轮 | 裁判均分 |
|---|---|---|---|
| with-notes | **41/60（68.3%）** | 13、12、16 | 6.8~7.9 |
| no-notes | **1/60（1.7%）** | 1、0、0 | 1.7~2.0 |

v1 的 1 条空空间通过是 `p14-timetravel-step`（通用机制蒙对），v2 已不再包含 p14。