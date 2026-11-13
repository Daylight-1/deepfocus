from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from deepfocus.api.router import router
from deepfocus.core.db import engine
from deepfocus.core.middleware import register_exception_handlers, register_middlewares
from deepfocus.agent.runtime import runtime

BASE_DIR = Path(__file__).resolve().parents[2]
WEB_DIST = BASE_DIR / "web" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await runtime.start()
    yield
    await runtime.stop()
    await engine.dispose()


app = FastAPI(title="DeepFocus", version="0.1.0", lifespan=lifespan)

register_exception_handlers(app)
register_middlewares(app)
app.include_router(router, prefix="/api/v1")

# ⭐ 静态前端必须最后挂：mount("/") 会吃掉所有未匹配路径，
#    放在 API 路由之前会把 /api/v1/* 抢走。
if WEB_DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(WEB_DIST), html=True), name="web")

