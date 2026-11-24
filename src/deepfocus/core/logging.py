"""日志配置：让每条日志都知道自己属于哪一次请求。

为什么需要它：
    现在错误响应体里有 `request_id`（`req_8f3a1c2d`），但日志里没有 ——
    用户报上来的 id 在日志里搜不到，线索是断的。
    接上之后才能"前端报错 → 后端日志"一条线串起来。

为什么用 ContextVar 而不是 request.state：
    `logging` 的调用可能发生在 service / repo / 中间件里，那些地方拿不到 Request 对象。
    ContextVar 是"当前异步执行上下文里的全局变量"：同一个请求的上下游都能读到，
    不同请求（不同 task）之间天然隔离。

覆盖不到的地方（已知限制）：
    uvicorn 自己的访问日志（`uvicorn.access`）用它自己的 formatter，
    格式里没有 request_id。要在那里也有，得替换 uvicorn 的 log_config ——
    收益小、风险大（容易把访问日志搞没），这里不做。

用法：
    启动时调一次 `setup_logging(get_settings().log_level)`；
    业务代码照旧 `logger = logging.getLogger(__name__)`，一个字都不用改。
"""

from __future__ import annotations

import logging
import logging.config
from contextvars import ContextVar

# 默认 "-" 而不是空串：没跑在请求里时（比如启动、脚本、定时任务）日志也能对齐
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

LOG_FORMAT = "%(asctime)s %(levelname)-5s %(request_id)-14s %(name)s  %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class RequestIdFilter(logging.Filter):
    """把当前上下文的 request_id 塞进每一条日志记录。

    Filter 必须挂在 handler 上（不是 logger 上）：logger 可能有多个 handler，
    挂在 logger 上只对部分记录生效，容易漏。
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def setup_logging(level: str = "INFO") -> None:
    """配置根 logger。uvicorn 自己的 logger 不动（见模块文档的已知限制）。"""
    logging.config.dictConfig(
        {
            "version": 1,
            # 不写这句，uvicorn / httpx 等已有 logger 会被静默禁用 —— 配日志最经典的坑
            "disable_existing_loggers": False,
            "filters": {"request_id": {"()": RequestIdFilter}},
            "formatters": {
                "console": {"format": LOG_FORMAT, "datefmt": DATE_FORMAT},
            },
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "console",
                    "filters": ["request_id"],
                    "stream": "ext://sys.stdout",  # 容器里就该写 stdout，交给 Docker 收集
                }
            },
            "root": {"handlers": ["console"], "level": level.upper()},
        }
    )
