"""决策节点：走一步（调一个工具 / 收工），把动作合成为 `tool_calls` 交给下游。"""

from typing import Literal
from uuid import uuid4

from langchain_core.messages import AIMessage, SystemMessage
from langgraph.graph import END
from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent import llm as llm_module
from deepfocus.agent.context import AgentContext
from deepfocus.agent.nodes.common import emit_thought
from deepfocus.agent.nodes.system import chat_system, react_system
from deepfocus.agent.react.schema import ActionStep, FinalStep
from deepfocus.agent.react.step import next_step
from deepfocus.agent.skills import effective_tools
from deepfocus.agent.state import ChatState


async def _decide(state: ChatState, runtime: Runtime[AgentContext]) -> Command:
    """工具模式：结构化走一步。

    ⚠️ 这里**不要** bind_tools：结构化输出与工具绑定互斥。
    """
    model = runtime.context.llm or llm_module.get_chat_model()
    system = react_system(state, runtime.context)
    step = await next_step(model, system, state["messages"])

    # 要在分叉之前推：最后那步"为什么可以回答了"也要让用户看见
    emit_thought(runtime, step.thought, state.get("tool_rounds", 0) + 1)

    if isinstance(step, ActionStep):
        # 白名单 = 本轮生效工具集：MCP 动态目录 / 本地全量，再按技能收窄（2026-12-08）。
        # 技能外的工具在这里就拦住，不让它流到 ToolNode —— 提示词里已经写明边界，
        # 真越界说明模型没读懂，记进 accept_failures 走 fallback，别让它执行。
        allowed = {t.name for t in effective_tools(runtime.context, state)}
        if step.tool not in allowed:
            spec = getattr(runtime.context, "skill", None)
            hint = (
                f"（本轮技能「{spec.name}」不允许用 {step.tool}）"
                if spec is not None
                else ""
            )
            return Command(
                update={"accept_failures": [f"模型选择了不存在的工具：{step.tool}{hint}"]},
                goto="fallback",
            )

    if isinstance(step, FinalStep):
        # 收工：只把"要点"写进 state，交给 write_answer 节点流式成文
        return Command(update={"final_outline": step.answer}, goto="write_answer")

    # 动作：合成一条带 tool_calls 的 AI 消息 —— 下游（ToolNode/确认卡/引用/留痕）全不改
    ai = AIMessage(
        content=step.thought,  # 让下一轮"记得自己为什么这么做"
        tool_calls=[
            {
                "name": step.tool,
                "args": step.args,
                "id": uuid4().hex,  # 必须与随后 ToolMessage 的 tool_call_id 一致
                "type": "tool_call",
            }
        ],
    )
    return Command(update={"messages": [ai]}, goto="tools")


async def _legacy(state: ChatState, runtime: Runtime[AgentContext]) -> Command:
    """旧路径（RAG_PREPASS=1 的 A/B 对照组）：一次调用，模型自己决定要不要工具。"""
    model = runtime.context.llm or llm_module.get_chat_model()
    ai = await model.ainvoke([SystemMessage(content=chat_system(state, runtime.context)), *state["messages"]])
    return Command(update={"messages": [ai]}, goto="tools" if ai.tool_calls else END)


def _quiz_outline(fb: dict) -> str:
    """把"刚作答的一轮卡片"整理成写作提纲（2026-11-28；2026-11-30 扩题型）。

    一轮可能有多道题 —— 全部答完才进来，所以按题列清楚，让模型逐个讲评。
    """
    items = fb.get("items") or []
    letters = "ABCDEF"
    lines: list[str] = []

    def label(options: list, idx) -> str:
        try:
            n = int(idx)
        except (TypeError, ValueError):
            return "?"
        return f"{letters[n]}. {options[n]}" if 0 <= n < len(options) else "?"

    def answer_text(options: list, answer: dict, qtype: str) -> str:
        if qtype == "multiple":
            idx = answer.get("indices") or []
            return "、".join(label(options, i) for i in idx) if idx else "?"
        if qtype == "true_false":
            return "正确" if answer.get("value") else "错误"
        if qtype == "fill":
            groups = answer.get("blanks") or []
            return "；".join(" / ".join(str(x) for x in g) for g in groups) or "?"
        if qtype == "short":
            return answer.get("reference") or "?"
        if qtype == "calc":
            return answer.get("final_answer") or answer.get("reference") or "?"
        return label(options, answer.get("index"))

    def user_text(options: list, ua: dict, qtype: str) -> str:
        if qtype == "multiple":
            idx = ua.get("choices") or []
            return "、".join(label(options, i) for i in idx) if idx else "（未选）"
        if qtype == "true_false":
            return "正确" if ua.get("value") else "错误"
        if qtype == "fill":
            vals = ua.get("blanks") or ([ua.get("text")] if ua.get("text") else [])
            return " / ".join(str(v) for v in vals) or "（未填）"
        if qtype == "short":
            return ua.get("text") or "（未答）"
        if qtype == "calc":
            final = ua.get("final") or "（未填）"
            return f"最终答案：{final}"
        return label(options, ua.get("choice"))

    for i, it in enumerate(items, 1):
        options = it.get("options") or []
        qtype = it.get("question_type") or "single"
        kind = {"multiple": "多选题", "true_false": "判断题", "fill": "填空题", "short": "简答题", "calc": "计算题"}.get(qtype, "单选题")
        verdict = "答对" if it.get("correct") else "答错"
        extra = ""
        if qtype in ("short", "calc"):
            extra = (
                f"\n得分：{it.get('score')}/{it.get('max_score')}"
                f"\n阅卷反馈：{it.get('feedback') or '（无）'}"
            )
            if qtype == "calc":
                fk = it.get("final_ok")
                extra += "\n最终答案校验：" + (
                    "等价" if fk is True else "不等价" if fk is False else "无法解析"
                )
        user_label = "学生答" if qtype in ("short", "calc") else "学生选"
        lines.append(
            f"第 {i} 题（{kind}）：{it.get('stem', '')}\n"
            f"{user_label}：{user_text(options, it.get('user_answer') or {}, qtype)}\n"
            f"正确答案：{answer_text(options, it.get('answer') or {}, qtype)}（{verdict}）"
            f"{extra}\n"
            f"参考解析：{it.get('explanation') or '（无）'}"
        )

    return "\n\n".join(lines) + "\n\n请逐题讲评：为什么正确答案是它；答错的题指出学生错在哪；最后用一两句话总结易错点。"


async def chat_model(
    state: ChatState, runtime: Runtime[AgentContext]
) -> Command[Literal["tools", "write_answer", "__end__"]]:
    """决策入口：工具模式走结构化一步；旧路径保持原样。"""
    if runtime.context.tool_mode:
        # 讲解轮（2026-11-28）：直接写讲评正文，**不再出新题**
        # （之前"先出题再讲解"会让用户觉得题目没完没了）
        fb = state.get("quiz_feedback") or {}
        if fb:
            return Command(update={"final_outline": _quiz_outline(fb)}, goto="write_answer")
        return await _decide(state, runtime)
    return await _legacy(state, runtime)