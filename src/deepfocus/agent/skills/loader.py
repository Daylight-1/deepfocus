"""技能加载：目录 → `SkillSpec`（2026-12-08）。

只做三件事：找文件、解析 frontmatter、校验。**不碰 DB、不调模型、不改全局状态**。

目录约定（和 agentskills.io 一致）：

    <root>/<skill-name>/SKILL.md

`name` 必须等于目录名 —— 否则 `get("study-plan")` 到底加载哪一份就没有唯一答案了。

宽松 vs 严格：
    `discover(strict=False)`（默认）把坏技能收进 `errors`，**不让一个写错的 md 把整个聊天拖挂**；
    但 `get()` 命中坏技能名时会抛 `SkillInvalid` 并带上原因 ——
    「不存在」和「存在但坏了」是两件事，混在一起会让排查从 5 分钟变成半小时。
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from deepfocus.agent.skills.spec import SkillSpec
from deepfocus.core.exceptions import SkillInvalid

SKILL_FILE = "SKILL.md"
# 规范原文：1~64 字符，^[a-z0-9]+(-[a-z0-9]+)*$
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
NAME_MAX = 64
DESC_MAX = 1024

_FRONTMATTER_RE = re.compile(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n?(.*)$", re.S)


def default_root() -> Path:
    """技能根目录：环境变量 `AGENT_SKILLS_DIR` > 仓库根 `skills/`。

    为什么向上找而不是写死 `parents[4]`：打包/换部署方式后层级会变，
    写死会在镜像里指向一个不存在的目录，表现成"所有技能都不存在"。

    ⚠️ 判据必须是「目录下真有 `*/SKILL.md`」：本包自己就叫 `agent/skills/`，
    只看"有没有 skills 子目录"会命中自己（实测第一次就撞上了），
    表现成 default_root() 指向代码包、技能表永远为空。
    """
    import os

    env = (os.getenv("AGENT_SKILLS_DIR") or "").strip()
    if env:
        return Path(env).expanduser()
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "skills"
        if candidate.is_dir() and any(candidate.glob("*/SKILL.md")):
            return candidate
    return here.parents[4] / "skills"


def split_frontmatter(text: str) -> tuple[dict, str]:
    """拆出 (frontmatter, 正文)。缺 frontmatter 直接报错：那说明这不是一份技能文件。"""
    body = text.lstrip("\ufeff")
    match = _FRONTMATTER_RE.match(body)
    if not match:
        raise SkillInvalid("SKILL.md 缺少 YAML frontmatter（先用 --- 包住 name/description）")
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        raise SkillInvalid(f"frontmatter 不是合法 YAML：{exc}") from exc
    if not isinstance(meta, dict):
        raise SkillInvalid("frontmatter 必须是键值对，不是列表或标量")
    return meta, match.group(2)


def _parse_allowed(meta: dict) -> tuple[str, ...] | None:
    """`allowed-tools` 接受两种写法：空格分隔的字符串（规范写法）或 YAML 列表。

    返回 None 表示「没配 = 不限制」。空列表/空串是配置错误 → 报错，
    不然"以为限制了、其实没限制"是最危险的失败方式。
    """
    raw = meta.get("allowed-tools", meta.get("allowed_tools"))
    if raw is None:
        return None
    if isinstance(raw, str):
        items = raw.split()
    elif isinstance(raw, (list, tuple)):
        items = [str(x) for x in raw]
    else:
        raise SkillInvalid("allowed-tools 只能是空格分隔的字符串或列表")
    items = [x.strip() for x in items if str(x).strip()]
    if not items:
        raise SkillInvalid("allowed-tools 配了但为空；不想限制就别写这个字段")
    return tuple(dict.fromkeys(items))  # 去重但保序


def parse_skill(text: str, *, dirname: str, path: Path | None = None) -> SkillSpec:
    """把 SKILL.md 的文本解析成 `SkillSpec`（纯函数，测试主入口）。"""
    meta, body = split_frontmatter(text)

    name = meta.get("name")
    if not isinstance(name, str) or not name.strip():
        raise SkillInvalid("frontmatter 缺 name")
    name = name.strip()
    if len(name) > NAME_MAX or not NAME_RE.match(name):
        raise SkillInvalid(f"name「{name}」不合规：只能小写字母/数字/连字符，≤{NAME_MAX} 字符")
    if name != dirname:
        raise SkillInvalid(f"name「{name}」必须与目录名「{dirname}」一致")

    description = meta.get("description")
    if not isinstance(description, str) or not description.strip():
        raise SkillInvalid("frontmatter 缺 description（要写清「做什么 + 什么时候用」）")
    description = description.strip()
    if len(description) > DESC_MAX:
        raise SkillInvalid(f"description 超过 {DESC_MAX} 字符，模型看的是短描述，请压缩")

    instructions = body.strip()
    if not instructions:
        raise SkillInvalid("SKILL.md 正文为空：技能的价值就是那段指令，不允许只有 frontmatter")

    metadata = meta.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise SkillInvalid("metadata 必须是键值对")
    version = metadata.get("version")

    return SkillSpec(
        name=name,
        description=description,
        instructions=instructions,
        allowed_tools=_parse_allowed(meta),
        version=str(version) if version is not None else None,
        path=path,
        metadata={str(k): str(v) for k, v in metadata.items()},
    )


def load_skill_dir(directory: Path) -> SkillSpec:
    """读一个技能目录。目录里必须有 `SKILL.md`（大小写敏感，和规范一致）。"""
    file = directory / SKILL_FILE
    if not file.is_file():
        raise SkillInvalid(f"{directory.name}：目录里没有 {SKILL_FILE}")
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as exc:
        raise SkillInvalid(f"{directory.name}：读不了 {SKILL_FILE}（{exc}）") from exc
    return parse_skill(text, dirname=directory.name, path=file)


def discover(root: Path, *, strict: bool = False) -> tuple[dict[str, SkillSpec], dict[str, str]]:
    """扫描根目录下的一级子目录，返回 (技能表, 坏技能及原因)。

    `strict=True` 时任何一个坏技能都直接抛 —— 给测试和 precheck 用；
    线上用宽松模式，坏技能只在被点名时才报错。
    """
    skills: dict[str, SkillSpec] = {}
    errors: dict[str, str] = {}
    if not root.is_dir():
        message = f"技能目录不存在：{root}"
        if strict:
            raise SkillInvalid(message)
        return skills, {"（根目录）": message}

    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or entry.name.startswith((".", "_")):
            continue  # 隐藏目录 / 下划线前缀 = 模板或草稿，不加载
        try:
            spec = load_skill_dir(entry)
        except SkillInvalid as exc:
            if strict:
                raise
            errors[entry.name] = exc.message
            continue
        skills[spec.name] = spec
    return skills, errors