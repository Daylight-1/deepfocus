"""用户设置（BYOK）：读写模型 Key，并把它交给 LLM 工厂。

三个安全约束：
  1. Key 只以密文入库（core/crypto.py），接口只回掩码；
  2. 读不到/解不开时**不报错、不猜测**，回落到服务端默认 Key；
  3. base_url 只做白名单校验（http/https），避免被当成 SSRF 跳板。
"""

from __future__ import annotations

from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.core import crypto
from deepfocus.core.exceptions import SettingInvalid
from deepfocus.core.config import get_settings
from deepfocus.repositories import user_setting_repo


def _check_base_url(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise SettingInvalid("base_url 必须是 http(s) 地址")
    return url.strip().rstrip("/")


def _server_defaults() -> dict:
    s = get_settings()
    key = s.llm_api_key
    return {
        "api_key": key.get_secret_value() if hasattr(key, "get_secret_value") else str(key or ""),
        "base_url": s.llm_base_url,
        "model": s.llm_model,
    }


def view(row) -> dict:
    """对外视图：只回掩码与来源。"""
    if row is None or not row.llm_api_key:
        # 没配 Key 不代表没配偏好：thinking_level / model 仍然要回显
        return {
            "configured": False,
            "source": "server",
            "api_key_mask": None,
            "base_url": row.llm_base_url if row else None,
            "model": row.llm_model if row else None,
            "thinking_level": row.thinking_level if row else "medium",
            "thinking_enabled": bool(getattr(row, "thinking_enabled", True)) if row else True,
            "enabled_models": list(getattr(row, "enabled_models", []) or []) if row else [],
            "model_group": getattr(row, "model_group", None) if row else None,
        }
    plain = crypto.decrypt(row.llm_api_key)
    if plain is None:
        # 换了密钥：当作未配置，提示重新填写
        return {
            "configured": False,
            "source": "server",
            "api_key_mask": None,
            "base_url": row.llm_base_url,
            "model": row.llm_model,
            "thinking_level": row.thinking_level,
            "thinking_enabled": bool(row.thinking_enabled),
            "enabled_models": list(row.enabled_models or []),
            "model_group": row.model_group,
            "warning": "已保存的 Key 解不开了（服务密钥变更），请重新填写",
        }
    return {
        "configured": True,
        "source": "user",
        "api_key_mask": crypto.mask(plain),
        "base_url": row.llm_base_url,
        "model": row.llm_model,
        "thinking_level": row.thinking_level,
        "thinking_enabled": bool(row.thinking_enabled),
        "enabled_models": list(row.enabled_models or []),
        "model_group": row.model_group,
    }


async def _validate_key(api_key: str, base_url: str | None, model: str | None) -> None:
    """用最小请求验证 Key 可用；失败抛 ValueError（接口转 400）。"""
    from deepfocus.agent.llm import build_chat_model

    try:
        m = build_chat_model(api_key=api_key, base_url=base_url, model=model, temperature=0)
        await m.ainvoke("ping")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).splitlines()[0][:160]
        raise SettingInvalid(f"Key 校验失败：{msg}") from exc


async def get_view(db: AsyncSession, user_id: int) -> dict:
    return view(await user_setting_repo.get(db, user_id))


async def save_llm(
    db: AsyncSession,
    user_id: int,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    thinking_level: str | None = None,
    thinking_enabled: bool | None = None,
    enabled_models: list[str] | None = None,
    model_group: str | None = None,
) -> dict:
    """保存设置。**None = 不改；空串 = 清空并回落默认**。"""
    key = (api_key or "").strip()
    if api_key is not None and key and len(key) < 8:
        raise SettingInvalid("API Key 太短了，检查一下是不是少复制了")
    if api_key is not None and key:
        # 保存前先试一次：Key 错了当场告诉用户，而不是等下一句话才报错
        await _validate_key(key, _check_base_url(base_url), (model or "").strip() or None)

    row = await user_setting_repo.get(db, user_id)
    if row is None:
        row = await user_setting_repo.upsert(db, user_id)
    if api_key is not None:
        row.llm_api_key = crypto.encrypt(key) if key else None
    if base_url is not None:
        row.llm_base_url = _check_base_url(base_url) or None
    if model is not None:
        row.llm_model = (model or "").strip() or None
    if thinking_level is not None:
        row.thinking_level = thinking_level
    if thinking_enabled is not None:
        row.thinking_enabled = thinking_enabled
    if model_group is not None:
        row.model_group = (model_group or '').strip() or None
    if enabled_models is not None:
        # 去重保序，顺便裁掉空串
        seen = []
        for m in enabled_models:
            m = (m or '').strip()
            if m and m not in seen:
                seen.append(m)
        row.enabled_models = seen
    await db.commit()
    await db.refresh(row)
    return view(row)


async def clear_llm(db: AsyncSession, user_id: int) -> dict:
    await user_setting_repo.clear_llm(db, user_id)
    await db.commit()
    return {
        "configured": False,
        "source": "server",
        "api_key_mask": None,
        "base_url": None,
        "model": None,
        "thinking_level": "medium",
        "thinking_enabled": True,
        "enabled_models": [],
        "model_group": None,
    }


async def get_llm_config(db: AsyncSession, user_id: int) -> dict:
    """给对话链路用：有用户 Key 就用用户的，否则回落到服务端默认。"""
    row = await user_setting_repo.get(db, user_id)
    if row is not None and row.llm_api_key:
        plain = crypto.decrypt(row.llm_api_key)
        if plain:
            default = _server_defaults()
            return {
                "api_key": plain,
                "base_url": row.llm_base_url or default["base_url"],
                "model": row.llm_model or default["model"],
                "thinking_level": (
                    row.thinking_level if bool(getattr(row, "thinking_enabled", True)) else "off"
                ),
                "source": "user",
            }
    # 没有自己的 Key：用服务端 Key，但**用户的模型/思考偏好仍然生效**
    default = _server_defaults()
    row = await user_setting_repo.get(db, user_id)
    return {
        **default,
        "model": (row.llm_model if row and row.llm_model else default["model"]),
        "base_url": (row.llm_base_url if row and row.llm_base_url else default["base_url"]),
        "thinking_level": (
            (row.thinking_level if row else "medium")
            if (not row or bool(getattr(row, "thinking_enabled", True)))
            else "off"
        ),
        "source": "server",
    }


async def detect_available(db: AsyncSession, user_id: int) -> dict:
    """用当前 Key 调 `GET {base_url}/models`，把供应商可用模型列出来。

    模型列表**直接来自 Key**，不在本地维护一份"我的模型"——
    这样用户换 Key 或供应商上新模型时，聊天框里立刻能看到。
    """
    import httpx

    cfg = await get_llm_config(db, user_id)
    base = (cfg.get("base_url") or "").rstrip("/")
    if not base:
        raise SettingInvalid("没有 base_url，先填一个 OpenAI 兼容地址")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(base + "/models", headers={"Authorization": f"Bearer {cfg['api_key']}"})
        if resp.status_code >= 400:
            raise SettingInvalid(f"获取失败（HTTP {resp.status_code}）：{resp.text[:120]}")
        payload = resp.json()
    except SettingInvalid:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SettingInvalid(f"获取失败：{str(exc)[:160]}") from exc

    rows = payload.get("data") or payload.get("models") or []
    ids = sorted({r.get("id") or r.get("model") or r.get("name") for r in rows if (r.get("id") or r.get("model") or r.get("name"))})
    return {"count": len(ids), "models": ids, "source": cfg.get("source"), "base_url": base}
