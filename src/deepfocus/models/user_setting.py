from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class UserSetting(Base):
    """用户级设置（2026-11-26）：目前存「自己的模型 Key / base_url / model」。

    为什么单独一张表而不是塞进 df_user：
      - 设置会继续长（主题、默认空间、导出偏好…），塞进账号表会让鉴权查询变重；
      - Key 要加密存，和口令哈希是两套处理，混在一张表容易被人一把 select 带走。

    ⚠️ `llm_api_key` 存的是 **Fernet 加密后的密文**（见 core/crypto.py），
       接口只返回掩码，绝不回明文。
    """

    __tablename__ = "df_user_setting"
    __table_args__ = {"comment": "用户设置：自带模型 Key 等（Key 加密存储）"}

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="用户 id（1:1）")
    llm_api_key: Mapped[str | None] = mapped_column(Text, comment="加密后的模型 API Key（可空）")
    llm_base_url: Mapped[str | None] = mapped_column(String(255), comment="自定义 base_url（可空）")
    llm_model: Mapped[str | None] = mapped_column(String(80), comment="自定义模型名（可空）")
    thinking_enabled: Mapped[bool] = mapped_column(
        Boolean,
        server_default="true",
        comment="是否允许选推理等级（设置页开关；档位在聊天框选）",
    )
    model_group: Mapped[str | None] = mapped_column(
        String(40), comment="这批模型的标签（如「阿里」），聊天框里按它分组显示"
    )
    enabled_models: Mapped[list] = mapped_column(
        JSONB,
        server_default='[]',
        comment="用户勾选启用的模型 id 列表（来自 Key 的可用模型）",
    )
    thinking_level: Mapped[str] = mapped_column(
        String(10),
        server_default="medium",
        comment="思考强度：off / low / medium / high（聊天页可改）",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), comment="更新时间"
    )