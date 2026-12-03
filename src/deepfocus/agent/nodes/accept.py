"""验收节点：按 TaskSpec 检查最终状态。

通过 → END；失败 → 最多回 chat_model 修 1 次；再失败 → fallback 明确告知。
"""

from __future__ import annotations

from typing import Literal

from langgraph.graph import END
from langgraph.runtime import Runtime
from langgraph.types import Command

from deepfocus.agent.acceptance import run_acceptance
from deepfocus.agent.context import AgentContext
from deepfocus.agent.state import ChatState
from deepfocus.agent.task import TaskSpec
from deepfocus.agent.taskplan import mark_accept


def _emit_task(runtime: Runtime[AgentContext], spec: TaskSpec, steps: list[dict]) -> None:
    writer = getattr(runtime, "stream_writer", None)
    if callable(writer):
        writer({"type": "task", "task": spec.model_dump(), "steps": steps})


async def accept(
    state: ChatState, runtime: Runtime[AgentContext]
) -> Command[Literal["__end__", "chat_model", "fallback"]]:
    data = state.get("task_spec")
    if not data:
        return Command(goto=END)

    try:
        spec = TaskSpec.model_validate(data)
    except Exception as exc:  # noqa: BLE001
        return Command(
            update={"accept_failures": [f"任务合同不合法：{type(exc).__name__}"]},
            goto="fallback",
        )

    failures = await run_acceptance(spec, state, runtime.context.toolbox)
    if not failures:
        done = spec.model_copy(update={"status": "done"})
        steps = mark_accept(state.get("task_steps") or [], [])
        _emit_task(runtime, done, steps)
        return Command(
            update={
                "task_spec": done.model_dump(),
                "accept_failures": [],
                "task_steps": steps,
            },
            goto=END,
        )

    steps = mark_accept(state.get("task_steps") or [], failures)
    _emit_task(runtime, spec, steps)
    if int(state.get("accept_round") or 0) >= 1:
        return Command(
            update={"accept_failures": failures, "task_steps": steps},
            goto="fallback",
        )

    return Command(
        update={
            "accept_round": int(state.get("accept_round") or 0) + 1,
            "accept_failures": failures,
            "task_steps": steps,
        },
        goto="chat_model",
    )