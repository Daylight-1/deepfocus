import asyncio
import os
import sys

import uvicorn

from deepfocus.core.config import get_settings
from deepfocus.core.logging import setup_logging

# 应用日志：必须在 serve() 之前配好，否则启动阶段（lifespan）的日志拿不到格式。
# uvicorn 之后会自己配它那几个 logger，但不动 root，所以这里的配置不会被打掉。
setup_logging(get_settings().log_level)

config = uvicorn.Config(
    "deepfocus.main:app",
    host=os.getenv("HOST", "127.0.0.1"),
    port=int(os.getenv("PORT", "8000")),
)
server = uvicorn.Server(config)

if sys.platform == "win32":
    # psycopg 的异步模式不支持 ProactorEventLoop
    asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop)
else:
    asyncio.run(server.serve())