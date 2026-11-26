"""记忆层单测（不连库）：注入渲染 + 写入参数校验。

为什么先测这两块：
  - `render_block` 是纯函数，预算/顺序/空层全在它里面，最容易回归；
  - `remember` 的 scope 校验在碰 DB 之前就该拦住（scope=space 忘了 space_id 是最典型的调用错）。
"""

import pytest

from deepfocus.services.memory import render_block, remember


def test_render_three_layers_in_order():
    block = render_block(
        {
            "session": ["本轮结论：先做 P1 迁移"],
            "global": ["目标岗位是 AI 应用全栈"],
            "space": ["这个空间有 3 个科目：MySQL / LangGraph / FastAPI"],
        }
    )
    lines = block.split("\n")
    assert lines[0].startswith("【全局记忆】")
    assert "目标岗位是 AI 应用全栈" in block
    # 顺序固定 global → space → session
    assert block.index("【全局记忆】") < block.index("【本空间记忆】") < block.index("【本次对话的记忆】")
    assert "- 本轮结论：先做 P1 迁移" in block


def test_render_skips_empty_layers():
    block = render_block({"global": ["只有全局"], "space": [], "session": []})
    assert "【全局记忆】" in block
    assert "本空间记忆" not in block
    assert "本次对话" not in block


def test_render_respects_char_budget():
    long_lines = ["很长的一条记忆" * 30 for _ in range(10)]  # 每条约 420 字
    block = render_block({"global": long_lines})
    # 全局层预算 300 字：第一条就超了，应该一条都不放
    assert block == "" or len(block) < 400


async def test_remember_requires_scope_keys():
    with pytest.raises(ValueError):
        await remember(None, user_id=1, scope="space", kind="fact", content="x")

    with pytest.raises(ValueError):
        await remember(None, user_id=1, scope="session", kind="fact", content="x")

    with pytest.raises(ValueError):
        await remember(None, user_id=1, scope="bad", kind="fact", content="x")

    with pytest.raises(ValueError):
        await remember(None, user_id=1, scope="global", kind="fact", content="   ")