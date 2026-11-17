# RAG 文档切分策略

本文说明当前实现如何把一份 Markdown 文本切成多个 chunk。代码位于
[`src/deepfocus/services/rag/splitter.py`](../src/deepfocus/services/rag/splitter.py)。

这里描述的是**当前代码实际行为**，不是对所有文档都适用的通用最佳实践。
策略参数仍需要结合后续检索评估来调整。

## 1. 目标与输入输出

切分的目标是把长文拆成可单独嵌入和检索的片段，同时尽量保留每段的标题上下文。
片段太大时，主题可能混杂；片段太小时，定义或解释可能失去必要上下文。

公开入口是 `split_document(text, source_name, settings=None)`：

- `text`：已经读取并转换成 Markdown 的文档文本。
- `source_name`：来源文件名或相对路径，用于选择文件类型参数及提供备用标题。
- `settings`：可选的 `RagSettings`；不传时使用当前 RAG 配置。
- 返回：`[{"heading": ..., "content": ...}, ...]`。

例如，输入：

```markdown
# 向量检索

向量检索会根据向量相似度查找相关内容。
```

输出的 chunk 大致如下：

```python
{
    "heading": "向量检索",
    "content": "向量检索\n\n向量检索会根据向量相似度查找相关内容。",
}
```

标题单独保存在 `heading` 字段，同时也会放进 `content`。后者是后续生成 embedding
使用的文本，因此即使正文与原文标题分开，嵌入文本仍带有主题线索。

切分器只处理文本结构，不调用 embedding API，也不写数据库。

## 2. 参数与 token 计数

| 参数 | 当前值 | 用途 |
|---|---:|---|
| `RAG_MAX_CHUNK_TOKENS` | 400 | 长块拆分时的目标 token 预算 |
| `RAG_MIN_CHUNK_TOKENS` | 60 | 普通文档短块合并阈值 |
| `RAG_SLIDE_MIN_CHUNK_TOKENS` | 1 | PPT 短块合并阈值 |
| `RAG_MIN_CHUNK_BODY_BUDGET_TOKENS` | 100 | heading 很长时正文预算的下限 |
| `RAG_EMBED_CONCURRENCY` | 5 | 同时执行的 embedding 请求数 |
| `RAG_EMBED_MAX_ATTEMPTS` | 3 | 单个 embedding 批次的总尝试次数 |
| `RAG_DB_INSERT_BATCH_SIZE` | 500 | 每次 flush 的数据库记录数 |
| `DOCUMENT_CHUNK_HEADING_MAX_LENGTH` | 200 字符 | 标题长度约束，与数据库字段共享 |
| `DOCUMENT_CHUNK_EMBEDDING_DIMENSIONS` | 1024 | 向量维度，与数据库列共享 |

RAG 参数由 [`RagSettings`](../src/deepfocus/services/rag/config.py) 提供默认值，
并可由同名环境变量覆盖；配置统一带 `RAG_` 前缀。无效的非正数会在配置加载时
报错；最大 chunk token 值至少为 100，普通/PPT 短块阈值和正文预算下限不得大于最大值。
`.env.example` 展示了可选的本地覆盖。

Embedding 服务的每批硬上限 10 条仍是 provider 约束，保留在 embedding 适配代码中，
不是可任意增加的运行参数。向量维度和 heading 长度也是数据库契约，不从环境覆盖。

`count_tokens()` 使用 `tiktoken` 的 `cl100k_base` 编码估算长度。它不是
DashScope embedding 的官方 tokenizer，因此估值不等于 API 的精确用量。
代码中的校准记录是：中文散文约高估 21%、代码约低估 17%、表格约低估 8%、
混合全文约高估 4%；25 条真实 chunk 的合计估值高约 8.8%。这些是已测样本的结果，
不保证其他语料也有相同偏差。

默认 400 是切分目标，不是严格上限。为了不留下极短碎片，短片段可能并入相邻块；
tokenizer 估值也可能与 API 计数不同。

## 3. 按文件类型选择参数

`split_document()` 根据 `source_name` 的扩展名选择参数：

- `.pptx`：使用独立的 `RAG_SLIDE_MIN_CHUNK_TOKENS`，默认值为 1，尽量保留短页，
  符合“一页一个知识点”的处理方式。
- 其他支持的来源：`min_tokens=60`。
- 文件名去掉扩展名后作为 `fallback_heading`，用于没有标题的正文。

随后统一调用内部函数 `_split_markdown()`。其中的处理顺序是：

1. `_cut_by_heading()`：按标题切出原始块。
2. `_merge_short()`：尝试合并短块。
3. `_split_long()`：拆分超长块。
4. `_to_chunk()`：生成最终的 `heading` 和 `content`。

## 4. 第一步：按 Markdown 标题切块

标题识别规则是：

```text
^(#{1,4})\s+(.+?)\s*$
```

因此识别 `#` 到 `####` 这四级 ATX 标题，要求井号后有空格和标题文字。
代码围栏内的内容不会被识别成标题。

切分时用标题路径记录章节上下文。例如：

```markdown
# RAG
介绍。
## 切分
按标题拆分文本。
## 嵌入
把文本转换成向量。
```

可能得到这些原始块：

```python
[
    {"heading": "RAG", "body": "介绍。"},
    {"heading": "RAG > 切分", "body": "按标题拆分文本。"},
    {"heading": "RAG > 嵌入", "body": "把文本转换成向量。"},
]
```

遇到新标题时，先结束之前的正文，再更新当前标题路径。回到较高层级时，
会删除已不适用的更深层标题。标题下没有正文的空块会被丢弃。

标题前的正文也可以成为块，此时 heading 为空；最终阶段会尝试使用文件名补标题。

## 5. 第二步：处理短块

`_merge_short()` 用 `count_tokens(body) < min_tokens` 判断正文是否过短，
判断时不包括 heading。

短块会先暂存，只有与相邻块存在公共标题路径时才合并。例如：

```text
RAG > 概念
RAG > 例子
```

两者公共路径是 `RAG`，可以合并；合并后 heading 使用公共路径，原来的子标题
会以 Markdown 粗体写回正文，避免丢失“概念”和“例子”的区分。

如果标题路径没有公共部分，短块会保持独立，不会跨顶级章节合并。文档末尾
剩下的短块会尝试并入前一个同路径块；无法合并时仍单独保留。因此 60 token
是合并阈值，不保证每个输出块都至少有 60 token。

## 6. 第三步：拆分超长块

`_split_long()` 先估算 heading 的 token 数，并从 400 的目标预算中扣除标题开销
（另预留 2 token 给分隔）。正文预算最低取 100 token。

正文没有超过预算时原样保留。超出时由 `_split_long_text()` 继续处理：

1. **先按空行拆段。** 如果几个普通段落可以放进预算，就打包成同一片。
2. **单个段落仍超预算时，按句末拆。** 当前识别的标点包括 `。！？；` 和换行。
3. **句子仍超预算时，使用 `_hard_cut()`。** 它通过二分搜索寻找 token 估值不超预算的最长字符前缀。

拆分后的片段继续使用原块的 heading，以保留主题上下文。低于 `min_tokens` 的
片段会尝试并入相邻片段：有前一片时并到前一片；第一片太短时，在存在后续片段的
情况下并到下一片。只有一个片段且它很短时仍会保留。

小碎片并入相邻片段后，结果可能略超预算。这是当前实现的取舍，不会再进行一次
强制切分。

## 7. 最终输出

`_to_chunk()` 为每个内部 `{heading, body}` 生成最终结构：

- 优先使用块自己的 heading；没有时使用文件名备用标题。
- 有标题时，`content` 由标题、空行和正文组成。
- 没有标题时，`content` 就是正文，`heading` 返回 `None`。

最终结果会被传给 embedding 流程。切分器本身不负责生成向量或保存 chunk。

## 8. 当前策略的边界

- 只识别 1 到 4 级、以 `#` 开头的标题；其他 Markdown 标题写法不在该正则覆盖范围内。
- 代码围栏检测针对反引号围栏，不是完整的 Markdown 解析器。
- 句末拆分规则主要覆盖中文标点，不等同于完整的中英文句子分析。
- token 计数是近似值，且没有使用 embedding 模型的官方 tokenizer。
- 长度统计不能单独证明 chunk 是否适合检索。400、60 等参数，以及是否需要 overlap，
  应在建立查询集后通过召回指标评估，而不是只追求块长分布。
