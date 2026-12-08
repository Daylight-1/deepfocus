from fastapi import APIRouter

from deepfocus.api.v1 import (
    admin,
    auth,
    checkins,
    conversations,
    documents,
    memories,
    plans,
    questions,
    settings,
    skills,
    spaces,
)
from deepfocus.api.v1.health import router as health_router

router=APIRouter()
router.include_router(health_router)
router.include_router(spaces.router, prefix="/spaces", tags=["spaces"])
router.include_router(conversations.router, prefix="/conversations", tags=["conversations"])
router.include_router(checkins.router, prefix="/checkins", tags=["checkins"])
router.include_router(documents.router, prefix="/documents", tags=["documents"])
router.include_router(plans.router, prefix="/plans", tags=["plans"])
# 题库：AI 出题 + 作答 + 错题本（2026-11-28）
router.include_router(questions.router, tags=["questions"])
# 记忆（三层作用域）：用户自己的记忆资产，可看/改/删
router.include_router(memories.router, prefix="/memories", tags=["memories"])
# 用户设置（BYOK）：自己的模型 Key / base_url / model
router.include_router(settings.router, prefix="/settings", tags=["settings"])
router.include_router(auth.router, prefix="/auth", tags=["auth"])
router.include_router(admin.router, prefix="/admin", tags=["admin"])
# 技能目录（2026-12-08）：随代码分发的静态资产，只读
router.include_router(skills.router, prefix="/skills", tags=["skills"])
