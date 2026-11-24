import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from deepfocus.core.config import get_settings
from deepfocus.core.exceptions import DomainError
from deepfocus.core.logging import request_id_var

# 上线前必须改成 False，否则会把表名、SQL、代码堆栈返回给用户
DEBUG = get_settings().env == "dev"

logger = logging.getLogger(__name__)


#--------------------------一、异常处理器------------------------------
def _error_response(request, code, message, status_code) -> JSONResponse:
    body = {"error": {
        "code": code,
        "message": message,
        # 响应体里的 id 和日志里的 id 是同一个值，用户报错时报它就能定位
        "request_id": getattr(request.state, "request_id", None),
    }}
    return JSONResponse(status_code=status_code, content=body)

# -------- ① 业务异常 --------
async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    # 业务异常（401/404/409…）是预期内的，不打 warning，否则正常流程刷屏
    return _error_response(request, exc.code, exc.message, exc.http_status)


# -------- ② 参数校验 --------
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # ⚠️ 只打"哪个字段错了"，不打 exc.errors() 全文 ——
    # 里面每项都带 "input": <用户输入原文>，密码字段会原样进日志。
    fields = [e.get("loc") for e in exc.errors()]
    logger.warning("参数校验失败 %s: %s", request.url.path, fields)
    return _error_response(request, "INVALID_INPUT", "请求参数有误", 422)


# -------- ③ 数据库约束冲突 --------
async def integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    # 只打异常类型 + 截断信息：exc.orig 里可能带 SQL 和参数值
    logger.warning("数据库约束冲突 %s: %s", request.url.path, str(exc.orig)[:200])
    return _error_response(request, "CONFLICT", "数据已存在或不符合约束", 409)


# -------- ④ 兜底 --------
async def general_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("未捕获异常: %s %s", request.method, request.url)
    return _error_response(request, "INTERNAL", "服务器内部错误", 500)


#---------------------------二、中间键--------------------------------
async def request_id_middleware(request: Request, call_next):
    rid = "req_" + uuid4().hex[:8]
    request.state.request_id = rid      # 响应体用
    token = request_id_var.set(rid)     # 日志用（ContextVar）
    try:
        return await call_next(request)
    finally:
        # 必须 reset：异步上下文会被复用，不还原的话 id 会串到后面的请求上
        request_id_var.reset(token)

#--------------------------三、统一注册--------------------------------
def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(IntegrityError, integrity_error_handler)
    app.add_exception_handler(Exception, general_exception_handler)


def register_middlewares(app: FastAPI) -> None:
    app.middleware("http")(request_id_middleware)
