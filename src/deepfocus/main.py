from contextlib import asynccontextmanager
from fastapi import FastAPI
from deepfocus.api.router import router
from deepfocus.core.db import engine
from deepfocus.core.middleware import register_exception_handlers, register_middlewares


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await engine.dispose()
app=FastAPI(title="DeepFocus", version="0.1.0", lifespan=lifespan)

register_exception_handlers(app)
register_middlewares(app)
app.include_router(router, prefix="/api/v1")
