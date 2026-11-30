"""SymPy 最终答案校验（纯函数，不调模型、不碰 DB）。

只做"最终答案是否数学等价"这一件事；过程分仍由 rubric 模型判。
安全：先做字符/标识符白名单，拒绝 `__` 和长标识符（防把 sympify 当 eval 用）。
"""

import re
import unicodedata

from sympy import E, Abs, Symbol, cos, exp, log, pi, simplify, sin, sqrt, tan
from sympy.parsing.sympy_parser import parse_expr

_ALLOWED = re.compile(r"^[0-9A-Za-z_+\-*/^()., ]+$")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FUNCS = {
    "sqrt": sqrt,
    "sin": sin,
    "cos": cos,
    "tan": tan,
    "log": log,
    "ln": log,
    "exp": exp,
    "abs": Abs,
    "pi": pi,
    "e": E,
}


def _parse(text: str):
    s = unicodedata.normalize("NFKC", str(text or "")).strip()
    s = (
        s.replace("π", "pi")
        .replace("×", "*")
        .replace("·", "*")
        .replace("÷", "/")
        .replace("−", "-")
        .replace("^", "**")
    )
    if not s or "__" in s or not _ALLOWED.fullmatch(s):
        return None
    names = {n for n in _IDENT.findall(s) if n not in _FUNCS}
    # 允许单字母变量；m/s 这种单位、中文、长单词都不解析，交给模型判
    if any(len(n) > 1 for n in names):
        return None
    local = {n: Symbol(n) for n in names}
    try:
        return parse_expr(s, local_dict={**_FUNCS, **local}, evaluate=True)
    except Exception:  # noqa: BLE001
        return None


def _check_one(expected: str, student: str) -> bool | None:
    a = _parse(expected)
    b = _parse(student)
    if a is None or b is None:
        return None
    try:
        if simplify(a - b) == 0:
            return True
        if a.is_number and b.is_number:
            return bool(abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(b))))
        return bool(a.equals(b))
    except Exception:  # noqa: BLE001
        return None


def _split(text: str) -> list[str]:
    """多个最终结果用分号分隔（如 49;9.8;3），逐项校验。"""
    parts = [p.strip() for p in re.split(r"[;；]", str(text or "")) if p.strip()]
    return parts or [str(text or "").strip()]


def check_equivalent(expected: str, student: str) -> bool | None:
    """True=等价，False=不等价，None=解析不了（交给模型判）。"""
    ex, st = _split(expected), _split(student)
    if len(ex) != len(st):
        # 标准答案有多个结果、学生只给一个，直接判不等价
        return False if len(ex) > 1 or len(st) > 1 else None
    results = [_check_one(a, b) for a, b in zip(ex, st)]
    if any(r is False for r in results):
        return False
    if all(r is True for r in results):
        return True
    return None