"""Agent 的工具定义（给模型看的"菜单"），按类别拆文件。

    notes.py  检索：search_notes / fetch_chunk_context
    study.py  统计：get_study_stats / list_spaces
    plan.py   计划：save_plan / list_plans / delete_plan（删除前 interrupt 确认）

三条硬规矩：
    1. 本包只做 schema + 参数转手，**不许 import sqlalchemy**（`agent/` 不碰 DB）；
    2. `user_id` 绝不进签名——身份从 `runtime.context` 来，模型伪造不了；
    3. **只读工具不打扰用户；改数据（`save_plan`）和删数据（`delete_plan`）都要 `interrupt` 硬停**，
       不靠模型"自觉问一句"（2026-11-25 用户定）。

接线时直接 `ToolNode(ALL_TOOLS)` + `model.bind_tools(ALL_TOOLS)`。
"""

from deepfocus.agent.tools.memory import recall_memory, remember_global, remember_space
from deepfocus.agent.tools.notes import (
    delete_note,
    fetch_chunk_context,
    list_notes,
    read_note,
    search_notes,
    write_note,
)
from deepfocus.agent.tools.plan import delete_plan, list_plans, save_plan
from deepfocus.agent.tools.quiz import create_questions, review_mistakes
from deepfocus.agent.tools.study import get_study_stats, list_spaces

# ⭐ 唯一工具清单：图的 ToolNode 和 bind_tools 都用它，别在别处再手抄一遍
ALL_TOOLS = [
    search_notes,
    fetch_chunk_context,
    list_notes,
    read_note,
    write_note,
    delete_note,
    create_questions,
    review_mistakes,
    get_study_stats,
    list_spaces,
    save_plan,
    list_plans,
    delete_plan,
    remember_space,
    remember_global,
    recall_memory,
]

__all__ = [
    "ALL_TOOLS",
    "delete_plan",
    "fetch_chunk_context",
    "get_study_stats",
    "list_plans",
    "list_spaces",
    "save_plan",
    "recall_memory",
    "remember_global",
    "remember_space",
    "search_notes",
    "list_notes",
    "read_note",
    "write_note",
    "delete_note",
    "create_questions",
    "review_mistakes",
]