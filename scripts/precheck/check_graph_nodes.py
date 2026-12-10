"""钉住主图的**节点集合**与**静态边**：数量或名字变了，这里必须红。

为什么单独一个脚本（2026-12-10）：
文档/注释里"8 节点 / 9 节点"飘过一次 —— 代码一直是 9 个 `add_node`（含 `fallback`），
但好几处文字写成 8。面试材料对数字最敏感，所以把"事实"变成一条可执行的断言：

  · 节点集合恰好是这 9 个（多一个少一个都红）
  · 静态边恰好 2 条：`START→dispatch`、`tools→after_tools`
  · `planner` / `reviewer` 必须在图里（flag 只决定是否空转，不决定是否注册）

用法：`.venv\\Scripts\\python.exe scripts\\precheck\\check_graph_nodes.py`
"""

from __future__ import annotations

import sys

from langgraph.checkpoint.memory import InMemorySaver

from deepfocus.agent.graph import build_graph

# 主图的真实节点（顺序与文档一致，便于对照 README 的表格）
EXPECTED = [
    "dispatch",
    "planner",
    "chat_model",
    "tools",
    "after_tools",
    "write_answer",
    "reviewer",
    "accept",
    "fallback",
]

# 只有这两条是静态边；其余跳转全是节点内 Command(goto=...)
EXPECTED_STATIC = {("__start__", "dispatch"), ("tools", "after_tools")}

RESERVED = {"__start__", "__end__"}


def main() -> int:
    checks: list[tuple[str, bool, str]] = []

    graph = build_graph(InMemorySaver())
    drawn = graph.get_graph()

    nodes = set(drawn.nodes) - RESERVED      # drawn.nodes 是 dict（id → Node）
    checks.append(
        (
            f"节点数 = {len(EXPECTED)}",
            len(nodes) == len(EXPECTED),
            f"实际 {len(nodes)} 个：{sorted(nodes)}",
        )
    )
    checks.append(
        (
            "节点名与文档一致",
            nodes == set(EXPECTED),
            f"多出 {sorted(nodes - set(EXPECTED))}；缺少 {sorted(set(EXPECTED) - nodes)}",
        )
    )

    static = {(e.source, e.target) for e in drawn.edges if not e.conditional}
    checks.append(
        (
            "静态边 = 2 条",
            static == EXPECTED_STATIC,
            f"实际 {sorted(static)}",
        )
    )

    # flag 只控制"是否空转"，不能控制"是否注册" —— 否则图会分叉成两张
    for name in ("planner", "reviewer"):
        present = name in nodes
        checks.append((f"{name} 始终注册", present, "在图里" if present else "不在图里"))

    failed = [c for c in checks if not c[1]]
    for title, ok, detail in checks:
        print(f"{'✓' if ok else '✗'} {title} —— {detail}")
    print(f"\n{len(checks) - len(failed)}/{len(checks)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())