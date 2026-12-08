from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from deepfocus.agent.runtime import runtime
from deepfocus.api.router import router
from deepfocus.core.db import engine
from deepfocus.core.middleware import register_exception_handlers, register_middlewares
from deepfocus.services import ingest_queue

BASE_DIR = Path(__file__).resolve().parents[2]
WEB_DIST = BASE_DIR / "web" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await runtime.start()
    # 入库后台队列（2026-12-08）：先起 worker，再把"上次没跑完"的任务捡回来
    await ingest_queue.start()
    await ingest_queue.recover()
    yield
    await ingest_queue.stop()
    await runtime.stop()
    await engine.dispose()


app = FastAPI(title="DeepFocus", version="0.1.0", lifespan=lifespan)

register_exception_handlers(app)
register_middlewares(app)
app.include_router(router, prefix="/api/v1")

# ⭐ 静态前端必须最后挂：mount("/") 会吃掉所有未匹配路径，
#    放在 API 路由之前会把 /api/v1/* 抢走。
class _NoCacheStatic(StaticFiles):
    """index.html 必须每次重新拉取，否则改完前端看到的还是旧 JS/CSS。

    2026-11-29 用户多次反馈"改了没生效"：StaticFiles 只给 ETag/Last-Modified，
    浏览器在同一个标签页里可能不肯重新校验 → 一直跑旧资源。
    这里对 .html 加 no-store；带 hash 的 assets 仍然允许长缓存。
    """

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if path.endswith(".html") or path in ("", "."):
            resp.headers["Cache-Control"] = "no-store, must-revalidate"
        elif "/assets/" in f"/{path}":
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


if WEB_DIST.is_dir():
    app.mount("/", _NoCacheStatic(directory=str(WEB_DIST), html=True), name="web")

