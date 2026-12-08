"""技能目录（2026-12-08）。

只读、无鉴权依赖的必要性：技能名/描述是随代码分发的静态资产，不含用户数据。
前端以后用它做"选技能"下拉；现在也能直接 `GET /skills` 自查"我装了哪些技能"。
"""

from fastapi import APIRouter

from deepfocus.agent.skills import load_registry

router = APIRouter()


@router.get("")
async def list_skills():
    """列出可用技能（只给名字、描述、版本，正文不出去 —— 那是给模型看的）。"""
    registry = load_registry()
    return {"items": registry.catalog(), "errors": dict(registry.errors)}