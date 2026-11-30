"""题库子图的图级上下文与状态。"""

import operator
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict


@dataclass
class QuizContext:
    """由 service 构造，经 `ainvoke(context=...)` 注入。

    `llm`：用户 BYOK 模型或 None（节点回落服务端默认）；
    `memory_block`：service 编译好的长期记忆片段（用户最近在学什么），
    用于让出题“围绕他正在学的内容”，不是聊天图的 messages。
    """

    llm: Any = None
    memory_block: str = ""


class QuizGenState(TypedDict):
    # —— plan 输入 ——
    materials: list[dict]        # [{index, source_name, heading, content}]
    types: list[str]             # 请求的题型（当前只有 single）
    counts: dict[str, int]       # 每种题型几道
    tag_vocab: list[str]         # 该科目已有标签，提示模型优先复用
    topic: str                   # 用户/模型提炼的关键词

    # —— plan 产出：Send 的任务清单 ——
    tasks: list[dict]            # [{type, count, tags}]；fan_out 据此发 Send

    # —— 各 generate_type worker 的产出：reducer 合并 ——
    drafts: Annotated[list[dict], operator.add]

    # —— validate 过滤后的最终结果（replace，不追加）——
    questions: list[dict]
    errors: Annotated[list[str], operator.add]