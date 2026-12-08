"""入库状态机（2026-12-08）：只定义"允许怎么流转"，不碰 DB、不碰业务。

为什么把这张表单独抽成一个模块：
    `df_document.status` 早就存在（`pending/processing/done/failed`），但代码里只写过 `done`，
    所以"状态"一直是个摆设。上了异步之后，状态是**唯一的进度真相**：
    前端、重试、崩溃恢复全靠它。如果各处自己去 `UPDATE ... SET status=...`，
    迟早出现"done 被改回 processing""failed 直接跳 done"这类没人测得出来的错。

约定：
    - 一切改状态的地方都先问 `can_transition(src, dst)`；
    - `DONE → PENDING` 是**显式允许**的：重传同名文件 = 重新处理（覆盖语义），
      不是"倒退"，所以不写进"非法"行列；
    - 真正禁止的是 `DONE → PROCESSING`（没经过排队就开干）和 `PENDING → DONE`（跳过了处理）。
"""

from __future__ import annotations

PENDING = "pending"
PROCESSING = "processing"
DONE = "done"
FAILED = "failed"

STATES = (PENDING, PROCESSING, DONE, FAILED)

ALLOWED: dict[str, frozenset[str]] = {
    PENDING: frozenset({PROCESSING, FAILED}),      # 排队 → 开干；排队时发现文件没了 → 失败
    PROCESSING: frozenset({DONE, FAILED}),         # 干完 / 干挂
    FAILED: frozenset({PENDING}),                  # 只有"重试"能把失败拉回队列
    DONE: frozenset({PENDING}),                    # 重传同名文件：重新处理（覆盖）
}

LABELS = {
    PENDING: "排队中",
    PROCESSING: "处理中",
    DONE: "就绪",
    FAILED: "处理失败",
}

# 还没结束的状态：前端据此决定要不要继续轮询
OPEN_STATES = frozenset({PENDING, PROCESSING})


def can_transition(src: str | None, dst: str) -> bool:
    """`src` 能不能走到 `dst`。未知状态一律 False（宁可报错，也不要默默写入脏状态）。"""
    return dst in ALLOWED.get(src or "", frozenset())


def label(state: str | None) -> str:
    return LABELS.get(state or "", state or "")


def is_open(state: str | None) -> bool:
    """这份资料还在处理中（前端轮询的判据）。"""
    return (state or "") in OPEN_STATES