from fastapi import APIRouter

from deepfocus.api.v1 import admin, auth, checkins, conversations, documents, plans, spaces
from deepfocus.api.v1.health import router as health_router

router=APIRouter()
router.include_router(health_router)
router.include_router(spaces.router, prefix="/spaces", tags=["spaces"])
router.include_router(conversations.router, prefix="/conversations", tags=["conversations"])
router.include_router(checkins.router, prefix="/checkins", tags=["checkins"])
router.include_router(documents.router, prefix="/documents", tags=["documents"])
router.include_router(plans.router, prefix="/plans", tags=["plans"])
router.include_router(auth.router, prefix="/auth", tags=["auth"])
router.include_router(admin.router, prefix="/admin", tags=["admin"])
