"""计划工具的**空间隔离**回归：Agent 也只能看/删当前空间的计划。

2026-12-01 P1 评测撞出来的真 bug：`PlanTools.list_plans` 没把 `space_id` 传下去，
评测空间里问“这周计划”时，模型把默认空间的 plan #32 读了出来。
"""

from types import SimpleNamespace

import deepfocus.services.agent.toolbox.plan as plan_tools_mod
from deepfocus.services.agent.toolbox.plan import PlanTools


class FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        pass


async def test_list_plans_scopes_to_current_space(monkeypatch):
    seen = {}

    async def fake_list(db, user_id, limit=20, space_id=None, subject_id=None):
        seen["space_id"] = space_id
        return []

    monkeypatch.setattr(plan_tools_mod.plan_repo, "list_by_user", fake_list)
    tools = PlanTools(lambda: FakeSession(), user_id=1, space_id=20)

    result = await tools.list_plans(5)

    assert seen["space_id"] == 20, "必须只查当前空间，不能把别的空间计划带进来"
    assert result["status"] == "empty"


async def test_delete_plan_rejects_other_space(monkeypatch):
    async def fake_get(db, user_id, plan_id):
        return SimpleNamespace(id=plan_id, space_id=9)  # 默认空间的计划

    monkeypatch.setattr(plan_tools_mod.plan_repo, "get_by_id", fake_get)
    tools = PlanTools(lambda: FakeSession(), user_id=1, space_id=20)

    result = await tools.delete_plan(32)

    assert result["status"] == "denied"
    assert "不属于当前空间" in result["error"]["message"]