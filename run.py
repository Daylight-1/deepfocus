import asyncio
import os
import sys

import uvicorn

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
