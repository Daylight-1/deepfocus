"""入库状态机（纯函数）。

为什么值得单独测：状态是前端进度、重试、崩溃恢复的唯一真相。
一旦某处代码把 `done` 直接改回 `processing`，或者 `pending` 直接跳 `done`，
表现是"资料显示就绪但搜不到内容"——不报错，只让人怀疑检索坏了。
"""

import pytest

from deepfocus.services.ingest_states import (
    ALLOWED,
    DONE,
    FAILED,
    PENDING,
    PROCESSING,
    STATES,
    can_transition,
    is_open,
    label,
)


@pytest.mark.parametrize(
    "src,dst",
    [
        (PENDING, PROCESSING),
        (PENDING, FAILED),
        (PROCESSING, DONE),
        (PROCESSING, FAILED),
        (FAILED, PENDING),
        (DONE, PENDING),      # 重传同名文件 = 重新处理
    ],
)
def test_allowed_transitions(src, dst):
    assert can_transition(src, dst)


@pytest.mark.parametrize(
    "src,dst",
    [
        (DONE, PROCESSING),   # 没经过排队就开干 = 丢了"谁在跑"的真相
        (PENDING, DONE),      # 跳过处理直接完成 = "显示就绪但搜不到"
        (DONE, FAILED),
        (FAILED, DONE),
        (FAILED, PROCESSING),
        (None, PENDING),
        ("", DONE),
        ("weird", PENDING),
    ],
)
def test_forbidden_transitions(src, dst):
    assert not can_transition(src, dst)


def test_every_state_has_rules():
    """新增状态必须同时写规则，否则 `can_transition` 会静默返回 False。"""
    assert set(ALLOWED) == set(STATES)


def test_open_states_drive_polling():
    assert is_open(PENDING) and is_open(PROCESSING)
    assert not is_open(DONE) and not is_open(FAILED)


def test_labels_are_human_readable():
    assert label(PENDING) == "排队中"
    assert label("weird") == "weird", "未知状态原样返回，别吞掉"