"""设置相关的请求 / 响应模型（2026-11-26）。

放在 schemas 层的原因和别的 schema 一样：路由文件只负责「解析 → 调 service → 返回」，
模型定义集中在 schemas，便于复用与文档生成；塞在 api 文件里会让路由层越长越乱。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AccountOut(BaseModel):
    """设置 / 个人主页头部：当前登录账号。"""

    user_id: int
    username: str
    created_at: datetime | None = None


class LlmSettingIn(BaseModel):
    """保存模型 Key / 偏好。

    语义：`None` = 不改；**空串 = 清空并回落默认**（例如 model="" 表示回到服务端默认模型）。
    """

    api_key: str | None = Field(default=None, max_length=255, description="留空表示不改；清空请用 DELETE")
    base_url: str | None = Field(default=None, max_length=255)
    model: str | None = Field(default=None, max_length=80)
    thinking_level: Literal["off", "low", "medium", "high"] | None = Field(
        default=None, description="推理档位（聊天框里选）"
    )
    thinking_enabled: bool | None = Field(
        default=None, description="是否允许选推理等级（设置页开关）"
    )
    enabled_models: list[str] | None = Field(
        default=None, description="勾选启用的模型 id（聊天框菜单就列这些）"
    )
    model_group: str | None = Field(
        default=None, max_length=40, description="这批模型的标签，如「阿里」"
    )


class LlmSettingOut(BaseModel):
    """当前模型配置视图：Key 只回掩码，并标明来源。"""

    configured: bool
    source: Literal["user", "server"]
    api_key_mask: str | None = None
    base_url: str | None = None
    model: str | None = None
    thinking_level: str = "medium"
    thinking_enabled: bool = True
    enabled_models: list[str] = []
    model_group: str | None = None
    warning: str | None = None


class AvailableModelsOut(BaseModel):
    """用当前 Key 探测到的供应商模型列表。"""

    count: int
    models: list[str]
    source: str
    base_url: str