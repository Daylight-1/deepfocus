"""钉住"会被面试官追问的数字"：节点 9 / 工具 16 / 技能 2。

为什么要有它（2026-12-10）：
文档里的数字最容易漂 —— 这一轮就发现 8 处写"8 节点"（实际 9）、5 处写"15 个工具"（实际 16）。
把数字变成断言之后，改代码忘了改文档就会红，而不是等面试时被戳穿。

它只断言**代码事实**（不从 markdown 里抓数字，那太脆）。
文档里引用这些数字时，请直接写 `check_counts.py` 的输出。

用法：`.venv\\Scripts\\python.exe scripts\\precheck\\check_counts.py`
"""

from __future__ import annotations

import sys

from deepfocus.agent.skills import default_root, discover
from deepfocus.agent.tools import ALL_TOOLS

# 与 README / AGENT.md / ARCH.md 的"现状"口径保持一致
EXPECTED_TOOLS = 16
EXPECTED_SKILLS = 2
EXPECTED_NODES = 9          # 与 check_graph_nodes.py 同源，这里顺带兜一层

# 允许出现"可选"的工具名（技能白名单会裁掉一部分，但 ALL_TOOLS 是全集）
REQUIRED_TOOLS = {
    "search_notes", "fetch_chunk_context", "list_notes", "read_note",
    "write_note", "delete_note", "create_questions", "review_mistakes",
    "get_study_stats", "list_spaces", "save_plan", "list_plans", "delete_plan",
    "remember_space", "remember_global", "recall_memory",
}


def main() -> int:
    checks: list[tuple[str, bool, str]] = []

    names = {t.name for t in ALL_TOOLS}
    checks.append((f"工具数 = {EXPECTED_TOOLS}", len(names) == EXPECTED_TOOLS, f"实际 {len(names)}"))
    checks.append(("工具名与文档一致", names == REQUIRED_TOOLS,
                   f"多出 {sorted(names - REQUIRED_TOOLS)}；缺少 {sorted(REQUIRED_TOOLS - names)}"))

    skill_map, bad = discover(default_root(), strict=True)
    checks.append((f"技能数 = {EXPECTED_SKILLS}", len(skill_map) == EXPECTED_SKILLS,
                   f"实际 {len(skill_map)}：{sorted(skill_map)}"))

    # 节点数由 check_graph_nodes.py 精确核对；这里只做"别删多了"的兜底
    from deepfocus.agent.graph import build_graph
    from langgraph.checkpoint.memory import InMemorySaver

    drawn = build_graph(InMemorySaver()).get_graph()
    node_count = len(set(drawn.nodes) - {"__start__", "__end__"})
    checks.append((f"节点数 = {EXPECTED_NODES}", node_count == EXPECTED_NODES, f"实际 {node_count}"))

    failed = [c for c in checks if not c[1]]
    for title, ok, detail in checks:
        print(f"{'✓' if ok else '✗'} {title} —— {detail}")
    print(f"\n{len(checks) - len(failed)}/{len(checks)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())