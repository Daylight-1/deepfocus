"""入口节点：校验上下文 + 清零本轮计数 + 超预算时压缩历史。不做业务判断。"""

from typing import Literal
import time

from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent.context import AgentContext
from deepfocus.agent.history import compact_if_needed
from deepfocus.agent.state import ChatState
from deepfocus.agent.task import TaskSpec
from deepfocus.agent.task_init import build_task_spec
from deepfocus.agent.taskplan import build_task_steps


async def dispatch(state: ChatState, runtime: Runtime[AgentContext]) -> Command[Literal["planner"]]:
    """校验 context 注入、清本轮计数、超预算压缩历史，然后去调模型。

    为什么清零必须放在一个地方：`state["messages"]` 跨轮累积（checkpoint 一直活着），
    但 `tool_rounds` / `cited_chunks` 是"本轮"的语义 —— 上一轮的 `[3]` 不能和这一轮的 `[3]`
    指向不同资料（引用编号也要复位）。

    2026-11-27 简化：原来按 `state.mode` 分流到 chat_model / plan_model，
    但 mode 在全仓只有一处写死 "chat"，plan 分支从未执行过 → 分支和节点一起删掉
    （"计划"是模型调 save_plan 工具 + 确认卡，不是一种模式）。

    2026-11-30 加历史压缩：阈值和切法见 `agent/history.py`。放在这里而不是新增节点，
    是为了保持图的形状（6 节点 / 2 条静态边，`AGENT.md` §5.1）。
    """
    ctx = runtime.context
    if ctx is None or ctx.toolbox is None:
        raise RuntimeError("AgentContext.toolbox 未注入：调用方漏传 context=")
    reset_cites = getattr(ctx.toolbox, "reset_cites", None)
    if callable(reset_cites):
        reset_cites()
    # ⚠️ 一轮级标记必须每轮清零：
    #   quiz_pushed —— 否则同一对话里第二轮的出题卡片永远不推（实测：AI 说"出了 1 道题"但没有卡片）
    #   quiz_feedback **不在这里清**：讲解轮就是靠它进图的（清掉的话讲解会退化成"又出题"）。
    #   普通聊天轮由 `chat_stream` 显式传空字典覆盖。
    update = {
        "tool_rounds": 0,
        "cited_chunks": [],
        "quiz_pushed": False,
        "accept_round": 0,
        "accept_failures": [],
        "tool_signatures": [],
        "task_started_at": time.time(),
        "supervisor_failures": [],
        # 多智能体（2026-12-08）：计划和打回理由都是"本轮"语义，必须每轮清，
        # 否则上一轮的计划会指挥这一轮（checkpoint 一直活着）
        "plan_goal": "",
        "plan_steps": [],
        "review_issues": [],
        "review_hint": "",
        "review_rounds": 0,
        "last_saved_plan_id": 0,
        "answer_draft": "",
    }
    # 任务合同：简单问答默认轻量合同；多步/写操作抽 TaskSpec。
    # 抽失败在 build_task_spec 内部回退，不阻塞本轮。
    task_spec = await build_task_spec(state, ctx)
    # 讲评轮/旧路径返回 None：必须覆盖旧合同，否则上一轮任务会被误验收
    update["task_spec"] = task_spec
    if task_spec:
        spec = TaskSpec.model_validate(task_spec)
        update["task_steps"] = [s.model_dump() for s in build_task_steps(spec)]
        runtime.stream_writer(
            {"type": "task", "task": task_spec, "steps": update["task_steps"]}
        )
    else:
        update["task_steps"] = []
    update.update(await compact_if_needed(state, ctx))
    return Command(update=update, goto="planner")
