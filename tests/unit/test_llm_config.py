"""生成模型 / 判分模型分离的配置测试（不连库、不调 API）。

背景（2026-11-23）：生成模型按成本换（qwen4-max → qwen3.7-plus，回答短了 45%），
但 RAGAS 的 faithfulness 是判分器算的，换判分器 = 换尺子，历史分数立刻不可比。
所以判分模型单独配置，不填时回退到 LLM_MODEL（等价于拆分前的行为）。
"""

import pytest

from deepfocus.core.config import Settings


def make_settings(**overrides):
    """只给必填项，跳过 .env 文件，避免本机真实配置干扰断言。"""
    base = dict(
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@localhost:5432/db",
        llm_api_key="sk-test",
        llm_base_url="https://example.com/v1",
        llm_model="gen-model",
        llm_temperature=0.5,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture(autouse=True)
def _clear_judge_env(monkeypatch):
    """config 模块 import 时会把 .env 灌进 os.environ，测试必须清掉才测得到回退。"""
    for key in ("JUDGE_MODEL", "JUDGE_TEMPERATURE", "LLM_MODEL", "LLM_TEMPERATURE"):
        monkeypatch.delenv(key, raising=False)


def test_judge_model_falls_back_to_llm_model():
    s = make_settings()
    assert s.judge_model == "gen-model"


def test_judge_temperature_falls_back_to_llm_temperature():
    s = make_settings()
    assert s.judge_temperature == 0.5


def test_judge_model_can_be_overridden():
    s = make_settings(judge_model="judge-model")
    assert s.llm_model == "gen-model"
    assert s.judge_model == "judge-model"


def test_blank_judge_model_treated_as_unset():
    # .env 里写成 JUDGE_MODEL="" 是最容易踩的写法：要当成「没配」，不能变成空模型名
    s = make_settings(judge_model="")
    assert s.judge_model == "gen-model"

    s2 = make_settings(judge_model="   ")
    assert s2.judge_model == "gen-model"


def test_judge_temperature_can_be_overridden():
    s = make_settings(judge_model="judge-model", judge_temperature=0.0)
    assert s.judge_temperature == 0.0
