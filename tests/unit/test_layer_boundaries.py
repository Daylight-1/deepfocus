"""分层边界的回归测试（2026-11-28）。

来自一次真实返工：`api/v1/questions.py` 里直接写了 4 个 Pydantic class，
异常也一律塞成 422 `ToolArgsInvalid`。ARCH §2 的规则是：
  - **路由文件里不许再写 Pydantic class**（契约模型都在 `schemas/`）
  - 路由里**不写 try/except**（异常由中间件按 `DomainError.code/http_status` 映射）
这里把它变成"改坏了会红"。
"""

import ast
import pathlib

API_DIR = pathlib.Path(__file__).resolve().parents[2] / "src" / "deepfocus" / "api" / "v1"
SERVICES_DIR = pathlib.Path(__file__).resolve().parents[2] / "src" / "deepfocus" / "services"


def _modules():
    return sorted(API_DIR.glob("*.py"))


def test_services_do_not_declare_pydantic_models():
    """服务层不许定义 Pydantic 模型（2026-11-30：QuizItem/QuizDraft 已挪到 schemas/）。

    规则来源：DECISIONS 2026-11-26 "Pydantic 模型一律放 schemas/"。
    服务层只 import 契约，不自己造；否则 HTTP 契约和内部 DTO 会各长一套。
    """
    offenders = []
    for f in SERVICES_DIR.rglob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            if any("BaseModel" in ast.unparse(base) for base in node.bases):
                offenders.append(f"{f.relative_to(SERVICES_DIR)}:{node.lineno} class {node.name}")
    assert not offenders, "Pydantic 模型必须放 schemas/，services/ 里不许定义：\n" + "\n".join(offenders)


def test_api_files_do_not_declare_pydantic_models():
    """路由目录里不该出现 `class X(BaseModel)`。"""
    offenders = []
    for f in _modules():
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            for base in node.bases:
                name = ast.unparse(base)
                if "BaseModel" in name:
                    offenders.append(f"{f.name}:{node.lineno} class {node.name}({name})")
    assert not offenders, "契约模型必须放 schemas/，路由里不许写：\n" + "\n".join(offenders)


def test_api_routes_do_not_swallow_errors():
    """路由层不该自己 try 住业务异常（交给中间件按 DomainError 映射）。

    ⚠️ 允许两种情况（都是流程控制，不是错误映射）：
      - `try/finally`（SSE 收尾落库要用）
      - `except asyncio.CancelledError`（客户端断开，要记 interrupted 再抛）
    违规的是：裸 `except`、`except Exception`、`except ValueError`。
    """
    offenders = []
    for f in _modules():
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try):
                continue
            for h in node.handlers:
                if h.type is None:                       # 裸 except
                    offenders.append(f"{f.name}:{node.lineno} bare except")
                elif "CancelledError" in ast.unparse(h.type):
                    continue                             # 允许：取消是流程控制
                elif {"Exception", "BaseException", "ValueError", "DomainError"} & set(
                    ast.unparse(h.type).split(".")[-1:]
                ):
                    offenders.append(f"{f.name}:{node.lineno} except {ast.unparse(h.type)}")
    assert not offenders, (
        "路由里不该自己吞业务异常（用 DomainError 子类 + 中间件映射）：\n" + "\n".join(offenders)
    )


def test_question_service_raises_domain_errors():
    """题目/错题不存在要抛专门的领域异常，不是裸 ValueError（否则只能映射成 500/422）。"""
    from deepfocus.core.exceptions import (
        DomainError,
        InsufficientMaterial,
        MistakeNotFound,
        QuestionNotFound,
    )

    for exc in (QuestionNotFound, MistakeNotFound, InsufficientMaterial):
        assert issubclass(exc, DomainError)
    assert QuestionNotFound.http_status == 404
    assert MistakeNotFound.http_status == 404
    assert InsufficientMaterial.http_status == 400