from fastapi import APIRouter
from deepfocus.api.v1.health import router as health_router
from deepfocus.api.v1 import spaces

router=APIRouter()
router.include_router(health_router)
router.include_router(spaces.router, prefix="/spaces", tags=["spaces"])
