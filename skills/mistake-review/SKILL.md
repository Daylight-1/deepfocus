---
name: mistake-review
description: 错题复盘与重练。用户说「我老是错」「错题怎么复习」「哪些知识点最弱」「帮我订个重练计划」「今天该复习哪些」时用；先按知识点聚类错题，再给出先后顺序。
allowed-tools: review_mistakes search_notes create_questions list_plans save_plan get_study_stats
metadata:
  version: "0.1.0"
  owner: deepfocus
---

# 错题复盘与重练

目标：**告诉用户"先练哪一簇、为什么、怎么练"**，不是把错题本念一遍。

## 步骤

1. `review_mistakes(subject="", limit=20, only_due=false)` —— 拿聚类结果。
   - 用户问"今天该复习哪些" → `only_due=true`；
   - 用户点名科目 → 填 `subject`；
   - `status=empty` 就停下，说明"还没有错题记录"，然后问他愿不愿意先做几道题（用 `create_questions`）。
2. 看 `order`：第一簇就是最该先练的。**只讲前 1~2 簇**，其余的用一句"后面还有 N 个知识点"带过。
3. 需要讲清"为什么错"时，用 `search_notes` 查这个知识点的原文（`query` 用簇的 `tag`），别凭印象解释。
4. 用户要"练一练" → `create_questions(count=3~5, topic=<簇的 tag>)`，出完不要在正文里复述题干。
5. 用户要"排进计划" → 先 `list_plans(limit=3)` 看有没有本周计划，再 `save_plan` 把重练条目写进 `day.items`
   （`detail` 写知识点，`steps` 写"重做错题 / 做 3 道同类题"，`refs` 用 `search_notes` 给的 `source_name`）。
   保存会弹确认卡，不要先问"要保存吗"。

## 怎么讲（3~6 行，不要长）

1. **最该先练的那一簇**：错了几次、平均掌握度、几题到期 —— 用 `order[].why` 里的事实，不要自己编数字；
2. **练什么**：具体到一个动作（"把 B+ 树的 4 道错题重做一遍，再各写一句为什么错"）；
3. **下面还有哪几簇**（只点名，不展开）；
4. 有到期题就说"今天有 N 题到期"，没有就明说"今天没有到期的"。

## 硬约束

- `priority` 这类分数**不要念给用户**（"优先级 3.17"没有意义），只讲依据。
- **不要逐题复述题干**：`items` 里只取 id 和知识点，题目本身让用户去题库看。
- `empty` 不等于"你学得没问题"：如实说"还没有错题记录"。
- 一簇题超过 8 道时只提"这一簇有 N 道"，不要让用户一次重做几十道。
- 不要承诺"练完就能考多少分"。