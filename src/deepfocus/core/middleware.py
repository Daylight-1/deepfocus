import logging
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from uuid import uuid4
from deepfocus.core.config import get_settings
from deepfocus.core.exceptions import DomainError

# 上线前必须改成 False，否则会把表名、SQL、代码堆栈返回给用户
DEBUG = get_settings().env == "dev"

logger = logging.getLogger(__name__)
#--------------------------一、异常处理器------------------------------
def _error_response(request, code, message, status_code) -> JSONResponse:
    body = {"error": {
        "code": code,
        "message": message,
        "request_id": getattr(request.state, "request_id", None),
    }}
    return JSONResponse(status_code=status_code, content=body)

# -------- ① 业务异常 --------
async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    return _error_response(request, exc.code, exc.message, exc.http_status)


# -------- ② 参数校验 --------
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    logger.warning("参数校验失败 %s: %s", request.url.path, exc.errors())
    return _error_response(request, "INVALID_INPUT", "请求参数有误", 422)


# -------- ③ 数据库约束冲突 --------
async def integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    logger.warning("数据库约束冲突: %s", exc.orig)
    return _error_response(request, "CONFLICT", "数据已存在或不符合约束", 409)


# -------- ④ 兜底 --------
async def general_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("未捕获异常: %s %s", request.method, request.url)
    return _error_response(request, "INTERNAL", "服务器内部错误", 500)


#---------------------------二、中间键--------------------------------
async def request_id_middleware(request: Request, call_next):
    request.state.request_id = "req_" + uuid4().hex[:8]
    return await call_next(request)

#--------------------------三、统一注册--------------------------------
def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(IntegrityError, integrity_error_handler)
    app.add_exception_handler(Exception, general_exception_handler)


def register_middlewares(app: FastAPI) -> None:
    app.middleware("http")(request_id_middleware)




