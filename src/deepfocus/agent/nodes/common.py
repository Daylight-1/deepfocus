"""节点层共用的常量与小工具。

只放"多个节点都要用"的东西；放这儿之前先问一句"是不是只有一个节点在用"。
"""

from datetime import datetime

from langgraph.runtime import Runtime

from deepfocus.agent.context import AgentContext

# 产品闸：一轮最多跑几轮工具（超过就去 fallback，防"查了还想查"）。
# 2026-11-28：4 → 6 → 8。真实"排一份计划"要 5~7 步（查统计 → 查科目 → 查章节 ×2~3 → 存 → 校验重试），
# 4 轮会砍在存之前，6 轮仍偶发不够（实测 3 次 search_notes 就吃掉一半）。
# 上限只是保险丝：不触发时零成本，触发时才多花钱。
MAX_TOOL_ROUNDS = 8

# 哪些工具返回的块要进引用列表（两级检索都算：一级召回 + 二级展开）
CITE_TOOLS = {"search_notes", "fetch_chunk_context"}

# 超预算时说的话：要能独立成话（用户只看到这一句，没有上下文）
FALLBACK_TEXT = "这一轮我查得有点多，先把已经确认的部分给你；想让我换个方向再查，直接说。"


def today_line() -> str:
    """把今天的日期写进系统提示。

    为什么必须显式给：模型没有时钟。之前它排计划写了「8-26」这种日期 —— 今天明明是 11-26，
    它凭空编了一个，计划和统计全对不上。
    """
    now = datetime.now()
    weekday = "一二三四五六日"[now.weekday()]
    return f"【今天】{now:%Y-%m-%d}（周{weekday}）"


def emit_thought(runtime: Runtime[AgentContext], text: str, step_no: int) -> None:
    """把这一步的思考推给前端（走 custom 事件通道，和 `sources` 同一条路）。

    只推不存：thought 的持久化靠 messages（content=thought），trace 另说。
    """
    writer = getattr(runtime, "stream_writer", None)
    if callable(writer):
        writer({"type": "thought", "text": text, "step": step_no})