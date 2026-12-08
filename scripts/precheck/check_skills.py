"""技能层 precheck：不连库、不调模型，只验"技能资产是否真的能被加载并收窄工具"。

为什么要这个脚本：`pytest` 里用的是临时目录造出来的假技能，测的是**解析器**；
这个脚本查的是**仓库里真实分发的那份** `skills/*/SKILL.md` ——
技能写坏了、名字和目录不一致、白名单里写了不存在的工具，这里会先红。

用法：
    .venv/Scripts/python.exe scripts/precheck/check_skills.py

覆盖：
    S1  根目录能被找到（不是指到 agent/skills 包里）
    S2  仓库里至少有一个技能，且 study-plan 可加载
    S3  study-plan 的白名单覆盖"排计划"必需工具，且不含写笔记/出题
    S4  白名单里的每个名字都能在 ALL_TOOLS 里找到（写错名字 = 静默失效）
    S5  按技能收窄后，工具集确实变小
    S6  系统提示里同时出现技能指令与白名单说明
    S7  未知技能抛 SkillNotFound（不静默回落）
    S8  坏技能被隔离在 errors 里，不影响好技能
    S9  `/技能名` 前缀解析
"""

from __future__ import annotations

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from deepfocus.agent.nodes.system import react_system  # noqa: E402
from deepfocus.agent.skills import (  # noqa: E402
    default_root,
    discover,
    effective_tools,
    load_registry,
    skill_from_content,
)
from deepfocus.agent.tools import ALL_TOOLS  # noqa: E402
from deepfocus.core.exceptions import SkillInvalid, SkillNotFound  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(tag: str, ok: bool, note: str = "") -> None:
    RESULTS.append((tag, ok, note))


def main() -> int:
    # S1 根目录
    root = default_root()
    check("S1 技能根目录", root.name == "skills" and (root / "study-plan").is_dir(), str(root))

    # S2 技能表
    registry = load_registry()
    names = registry.names()
    check("S2 技能表非空", "study-plan" in names, f"names={names}")
    check("S2b 没有加载失败的技能", not registry.errors, f"errors={dict(registry.errors)}")

    try:
        spec = registry.get("study-plan")
    except (SkillNotFound, SkillInvalid) as exc:
        check("S3 study-plan 可加载", False, getattr(exc, "message", str(exc)))
        report()
        return 1

    allowed = set(spec.allowed_tools or ())
    need = {"list_spaces", "get_study_stats", "save_plan"}
    check("S3 白名单覆盖必需工具", need <= allowed, f"缺 {sorted(need - allowed)}")
    check(
        "S3b 白名单不含写笔记/出题",
        not (allowed & {"write_note", "delete_note", "create_questions"}),
        f"多出 {sorted(allowed & {'write_note', 'delete_note', 'create_questions'})}",
    )

    known = {t.name for t in ALL_TOOLS}
    unknown = sorted(allowed - known)
    check("S4 白名单名字都存在", not unknown, f"不存在的工具：{unknown}")

    narrowed = effective_tools(SimpleNamespace(tools=None, skill=None), {"skill": "study-plan"})
    check(
        "S5 收窄后工具集变小",
        0 < len(narrowed) < len(ALL_TOOLS),
        f"{len(ALL_TOOLS)} → {len(narrowed)}",
    )

    prompt = react_system({"skill": "study-plan"}, SimpleNamespace(tools=None, skill=None, memory_block=""))
    check("S6 提示含技能指令", "当前技能：study-plan" in prompt and "save_plan" in prompt)
    check("S6b 提示含白名单说明", "本技能只允许使用这些工具" in prompt)
    check("S6c 白名单外工具不在目录里", "- write_note(" not in prompt)

    try:
        registry.get("ghost-skill")
    except SkillNotFound as exc:
        check("S7 未知技能报错", "ghost-skill" in exc.message, exc.message[:60])
    except SkillInvalid as exc:  # pragma: no cover - 不该走到这里
        check("S7 未知技能报错", False, f"报成了 SkillInvalid：{exc.message[:60]}")
    else:  # pragma: no cover
        check("S7 未知技能报错", False, "没有抛错（静默回落了）")

    with TemporaryDirectory() as tmp:
        base = Path(tmp)
        good = base / "demo-skill"
        good.mkdir()
        (good / "SKILL.md").write_text(
            "---\nname: demo-skill\ndescription: 演示\n---\n\n做演示。\n", encoding="utf-8"
        )
        bad = base / "broken-skill"
        bad.mkdir()
        (bad / "SKILL.md").write_text("没有 frontmatter", encoding="utf-8")
        skills, errors = discover(base)
        check(
            "S8 坏技能被隔离",
            list(skills) == ["demo-skill"] and "broken-skill" in errors,
            f"skills={list(skills)} errors={list(errors)}",
        )

    check("S9 /技能名 前缀", skill_from_content("/study-plan 排这周") == "study-plan")
    check("S9b 普通文本不误判", skill_from_content("帮我排这周") is None)

    return report()


def report() -> int:
    print()
    for tag, ok, note in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {tag:<28} | {note}")
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n{passed}/{len(RESULTS)} passed")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())