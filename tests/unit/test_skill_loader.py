"""技能加载与白名单（纯单测，不连库、不调模型）。

钉的三件事：
  1. 仓库里真实的 `study-plan` 能被加载（不是"示例代码写完了"而已）；
  2. 坏技能 / 名字不一致 / 缺字段 → **明确报错**，不是静默跳过；
  3. 白名单只做收窄，不会凭空造工具；未知技能名不许回落成"没有技能"。
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from deepfocus.agent.nodes.system import react_system
from deepfocus.agent.skills import (
    SkillSpec,
    default_root,
    discover,
    effective_tools,
    get_skill,
    load_registry,
    parse_skill,
    skill_from_content,
    skill_of,
    tools_for_skill,
)
from deepfocus.core.exceptions import SkillInvalid, SkillNotFound

GOOD = """---
name: demo-skill
description: 演示用。用户说「试试技能」时用。
allowed-tools: search_notes save_plan
metadata:
  version: "1.2.3"
---

先检索，再保存。
"""


def _write(root: Path, dirname: str, text: str) -> Path:
    directory = root / dirname
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(text, encoding="utf-8")
    return directory


# ---------------------------------------------------------------- 真实技能（随代码分发）


def test_bundled_study_plan_loads():
    """仓库里的 study-plan 必须能被加载出白名单 —— 它是"技能真的能用"的唯一证据。"""
    spec = get_skill("study-plan")

    assert spec.name == "study-plan"
    assert "排学习计划" in spec.description
    assert spec.allowed_tools is not None
    assert "save_plan" in spec.allowed_tools
    # 排计划不需要写笔记/出题，白名单必须把它们挡在外面
    assert "write_note" not in spec.allowed_tools
    assert "create_questions" not in spec.allowed_tools
    assert spec.version == "0.1.0"
    assert "save_plan" in spec.render(), "渲染出来的提示必须告诉模型白名单"


def test_default_root_points_at_repo_skills():
    root = default_root()
    assert root.name == "skills"
    assert (root / "study-plan" / "SKILL.md").is_file(), f"指向了错误目录：{root}"


def test_registry_catalog_has_no_instructions():
    """目录接口只给元信息：正文是给模型看的，不必出口到前端。"""
    registry = load_registry()
    items = registry.catalog()
    assert items and set(items[0]) == {"name", "description", "version"}


# ---------------------------------------------------------------- 解析与校验


def test_parse_ok(tmp_path):
    spec = parse_skill(GOOD, dirname="demo-skill", path=tmp_path / "SKILL.md")

    assert spec.allowed_tools == ("search_notes", "save_plan")
    assert spec.version == "1.2.3"
    assert spec.instructions.strip() == "先检索，再保存。"


def test_allowed_tools_accepts_yaml_list(tmp_path):
    text = GOOD.replace("allowed-tools: search_notes save_plan", "allowed-tools:\n  - search_notes")
    spec = parse_skill(text, dirname="demo-skill")
    assert spec.allowed_tools == ("search_notes",)


def test_no_allowed_tools_means_unrestricted():
    text = GOOD.replace("allowed-tools: search_notes save_plan\n", "")
    spec = parse_skill(text, dirname="demo-skill")
    assert spec.allowed_tools is None
    assert "只允许" not in spec.render()


def test_empty_allowed_tools_is_rejected():
    """「配了但为空」= 以为限制了其实没限制，是最危险的配置错误。"""
    text = GOOD.replace("allowed-tools: search_notes save_plan", "allowed-tools: []")
    with pytest.raises(SkillInvalid, match="不想限制就别写"):
        parse_skill(text, dirname="demo-skill")


def test_name_must_match_directory():
    with pytest.raises(SkillInvalid, match="必须与目录名"):
        parse_skill(GOOD, dirname="other-skill")


def test_bad_name_chars_rejected():
    text = GOOD.replace("name: demo-skill", "name: Demo_Skill")
    with pytest.raises(SkillInvalid, match="不合规"):
        parse_skill(text, dirname="Demo_Skill")


def test_missing_description_rejected():
    text = GOOD.replace("description: 演示用。用户说「试试技能」时用。\n", "")
    with pytest.raises(SkillInvalid, match="description"):
        parse_skill(text, dirname="demo-skill")


def test_missing_frontmatter_rejected():
    with pytest.raises(SkillInvalid, match="frontmatter"):
        parse_skill("# 只有正文\n", dirname="demo-skill")


def test_empty_instructions_rejected():
    """只有 frontmatter 的技能没有价值：正文才是给模型的指令。"""
    text = "---\nname: demo-skill\ndescription: 演示\n---\n\n"
    with pytest.raises(SkillInvalid, match="正文为空"):
        parse_skill(text, dirname="demo-skill")


def test_discover_collects_errors_without_killing_registry(tmp_path):
    """一个坏技能不能把整个技能表拖挂（线上宽松模式）。"""
    _write(tmp_path, "demo-skill", GOOD)
    _write(tmp_path, "broken-skill", "没有 frontmatter")
    _write(tmp_path, ".hidden", GOOD)          # 隐藏目录不加载

    skills, errors = discover(tmp_path)

    assert list(skills) == ["demo-skill"]
    assert "broken-skill" in errors
    assert ".hidden" not in skills


def test_discover_strict_raises(tmp_path):
    _write(tmp_path, "broken-skill", "没有 frontmatter")
    with pytest.raises(SkillInvalid):
        discover(tmp_path, strict=True)


def test_missing_root_is_reported(tmp_path):
    skills, errors = discover(tmp_path / "nope")
    assert skills == {}
    assert "（根目录）" in errors


# ---------------------------------------------------------------- 取用：不存在 vs 存在但坏了


def test_unknown_skill_lists_available(tmp_path):
    _write(tmp_path, "demo-skill", GOOD)
    registry = load_registry(tmp_path, refresh=True)

    with pytest.raises(SkillNotFound, match="demo-skill"):
        registry.get("no-such-skill")


def test_broken_skill_reports_reason(tmp_path):
    """「不存在」和「存在但坏了」必须分开报，否则排查方向会错。"""
    _write(tmp_path, "broken-skill", "没有 frontmatter")
    registry = load_registry(tmp_path, refresh=True)

    with pytest.raises(SkillInvalid, match="frontmatter"):
        registry.get("broken-skill")


def test_empty_name_rejected(tmp_path):
    _write(tmp_path, "demo-skill", GOOD)
    registry = load_registry(tmp_path, refresh=True)
    with pytest.raises(SkillNotFound):
        registry.get("")


# ---------------------------------------------------------------- 白名单收窄


def test_tools_for_skill_filters_and_dedupes():
    tools = [SimpleNamespace(name=n) for n in ("search_notes", "write_note", "save_plan")]
    spec = SkillSpec(name="s", description="d", instructions="i", allowed_tools=("search_notes", "save_plan"))

    kept = [t.name for t in tools_for_skill(tools, spec)]
    assert kept == ["search_notes", "save_plan"]


def test_tools_for_skill_without_spec_returns_all():
    from deepfocus.agent.tools import ALL_TOOLS

    assert len(tools_for_skill(None, None)) == len(ALL_TOOLS)


def test_tools_for_skill_ignores_unknown_names():
    """白名单里写了不存在的工具 → 忽略，不会凭空造一个（也说明配置写错了）。"""
    tools = [SimpleNamespace(name="search_notes")]
    spec = SkillSpec(name="s", description="d", instructions="i", allowed_tools=("search_notes", "ghost_tool"))
    assert [t.name for t in tools_for_skill(tools, spec)] == ["search_notes"]


def test_effective_tools_uses_state_skill():
    """技能名在 state 里 → 工具集按白名单收窄（resume 之后也成立的关键）。"""
    ctx = SimpleNamespace(tools=None, skill=None)
    narrowed = effective_tools(ctx, {"skill": "study-plan"})

    names = {t.name for t in narrowed}
    assert "save_plan" in names
    assert "write_note" not in names
    assert "delete_note" not in names


def test_effective_tools_without_skill_is_full():
    from deepfocus.agent.tools import ALL_TOOLS

    ctx = SimpleNamespace(tools=None, skill=None)
    assert len(effective_tools(ctx, {})) == len(ALL_TOOLS)


def test_skill_of_caches_on_ctx():
    ctx = SimpleNamespace(tools=None, skill=None)
    first = skill_of({"skill": "study-plan"}, ctx)
    second = skill_of({"skill": "study-plan"}, ctx)

    assert first is second and first is ctx.skill


def test_skill_of_rejects_unknown():
    ctx = SimpleNamespace(tools=None, skill=None)
    with pytest.raises(SkillNotFound):
        skill_of({"skill": "ghost"}, ctx)


# ---------------------------------------------------------------- `/技能名` 触发


@pytest.mark.parametrize(
    "content,expected",
    [
        ("/study-plan 帮我排这周", "study-plan"),
        ("  /study-plan", "study-plan"),
        ("帮我排这周", None),
        ("/ 空的", None),
        ("/Study-Plan 大写不行", None),
    ],
)
def test_skill_from_content(content, expected):
    assert skill_from_content(content) == expected


# ---------------------------------------------------------------- 系统提示


def test_react_system_injects_skill_and_narrows_catalog():
    ctx = SimpleNamespace(tools=None, skill=None, memory_block="")
    state = {"skill": "study-plan"}

    prompt = react_system(state, ctx)

    assert "当前技能：study-plan" in prompt
    assert "本技能只允许使用这些工具" in prompt
    assert "save_plan" in prompt
    # 白名单外的工具不能出现在"可用工具"清单里，模型才不会反复试
    assert "- write_note(" not in prompt
    assert "- delete_note(" not in prompt


def test_react_system_without_skill_has_full_catalog():
    ctx = SimpleNamespace(tools=None, skill=None, memory_block="")
    prompt = react_system({}, ctx)
    assert "当前技能" not in prompt
    assert "- write_note(" in prompt