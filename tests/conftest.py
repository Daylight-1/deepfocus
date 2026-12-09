"""pytest 共享配置

这里的测试分两类：
  tests/unit/    纯函数，不连库不调模型（ms 级）
  tests/api/     走 ASGI client，需要测试库（以后加）
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))          # 让测试能 import scripts.eval.check_retrieval
sys.path.insert(0, str(ROOT / "src"))  # deepfocus 包


@pytest.fixture(autouse=True)
def _multi_agent_off_by_default(monkeypatch):
    """单测**默认**把多智能体关掉（2026-12-09）。

    为什么：`AGENT_MULTI_AGENT_ENABLED` 是读 `.env` 的。本机验收时一旦把它打开，
    依赖"真流式"的测试（`test_chat_stream`）会突然变成"审稿前置 + 一次性推"而集体失败 ——
    测试行为不该由某次调试写进 `.env` 的值决定。
    要测开着的路径，测试里自己 `monkeypatch.setattr(ma, "get_agent_settings", ...)` 覆盖本 fixture
    （见 `tests/unit/test_multi_agent.py::_set_flag`）。
    """
    import deepfocus.agent.multi_agent as ma

    monkeypatch.setattr(
        ma,
        "get_agent_settings",
        lambda: SimpleNamespace(multi_agent_enabled=False, review_max_rounds=1),
    )