"""plan 节点 + fan_out 条件边：把请求拆成按题型的 Send 任务。"""

from langgraph.types import Send

from deepfocus.agent.subgraphs.quiz.nodes.generate_type import GENERATORS
from deepfocus.agent.subgraphs.quiz.state import QuizGenState


def plan(state: QuizGenState) -> dict:
    """校验题型、拆数量、分配标签；不调模型、不碰 DB。"""
    # 以 generate_type 的 registry 为唯一真相，避免两处手写题型清单漂移
    supported = set(GENERATORS)
    errors: list[str] = []
    tasks: list[dict] = []

    tag_vocab = [t for t in (state.get("tag_vocab") or []) if t]
    types = list(state.get("types") or ["single"])
    counts = state.get("counts") or {}

    for i, qtype in enumerate(types):
        if qtype not in supported:
            errors.append(f"暂不支持的题型：{qtype}")
            continue
        count = max(0, int(counts.get(qtype, 0)))
        if count <= 0:
            continue
        # 标签按题型轮转分配，避免每个 worker 都拿同一批
        tags = tag_vocab[i::max(1, len(types))][:5]
        tasks.append({"type": qtype, "count": count, "tags": tags})

    if not tasks and not errors:
        errors.append("没有可生成的题型/数量")
    return {"tasks": tasks, "errors": errors}


def fan_out(state: QuizGenState):
    """条件边：有任务就发 N 个 Send；没有就去 validate 收尾。"""
    tasks = state.get("tasks") or []
    if not tasks:
        return "validate"
    materials = state.get("materials") or []
    tag_vocab = state.get("tag_vocab") or []
    topic = state.get("topic") or ""
    return [
        Send(
            "generate_type",
            {
                "type": t["type"],
                "count": t["count"],
                "tags": t.get("tags") or [],
                "materials": materials,
                "tag_vocab": tag_vocab,
                "topic": topic,
            },
        )
        for t in tasks
    ]