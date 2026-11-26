"""用户设置的仓储：单表读写，不 commit。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.models.user_setting import UserSetting


async def get(db: AsyncSession, user_id: int) -> UserSetting | None:
    return await db.scalar(select(UserSetting).where(UserSetting.user_id == user_id))


async def upsert(
    db: AsyncSession,
    user_id: int,
    *,
    llm_api_key: str | None = None,
    llm_base_url: str | None = None,
    llm_model: str | None = None,
    thinking_level: str | None = None,
    thinking_enabled: bool | None = None,
    enabled_models: list[str] | None = None,
    model_group: str | None = None,
) -> UserSetting:
    row = await get(db, user_id)
    if row is None:
        row = UserSetting(
            user_id=user_id,
            llm_api_key=llm_api_key,
            llm_base_url=llm_base_url,
            llm_model=llm_model,
            thinking_level=thinking_level or "medium",
            thinking_enabled=True if thinking_enabled is None else thinking_enabled,
            enabled_models=enabled_models or [],
            model_group=model_group,
        )
        db.add(row)
    else:
        if llm_api_key is not None:
            row.llm_api_key = llm_api_key
        if llm_base_url is not None:
            row.llm_base_url = llm_base_url
        if llm_model is not None:
            row.llm_model = llm_model
        if thinking_level is not None:
            row.thinking_level = thinking_level
        if thinking_enabled is not None:
            row.thinking_enabled = thinking_enabled
        if enabled_models is not None:
            row.enabled_models = enabled_models
        if model_group is not None:
            row.model_group = model_group
    await db.flush()
    await db.refresh(row)
    return row


async def clear_llm(db: AsyncSession, user_id: int) -> None:
    row = await get(db, user_id)
    if row is None:
        return
    row.llm_api_key = None
    row.llm_base_url = None
    row.llm_model = None
    # thinking_level 不清：那是偏好，不是密钥
    await db.flush()