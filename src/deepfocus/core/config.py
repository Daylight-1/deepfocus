from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[3]

# pydantic 的 env_file 只把 .env 读进 Settings 自己的字段，**不会写进 os.environ**；
# 而 retrieval 等模块是直接 os.getenv 取值的（RAG_TOP_K、RAG_SECTION_EXPAND*）。
# 这里显式灌一次，让「写在 .env 里」和「命令行 export」表现一致。
# override=False：外部已设的值优先，.env 不会静默盖掉命令行传进来的配置。
load_dotenv(BASE_DIR / ".env", override=False)

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")

    env: Literal["dev", "prod"] = "dev"
    database_url: str
    llm_api_key: SecretStr
    llm_base_url: str
    llm_model: str
    log_level: str = "INFO"
    llm_temperature: float

    # 判分模型与生成模型分离（2026-11-23）：
    # 生成模型可以随成本换（qwen4-max → qwen3.7-plus），但 RAGAS 的 faithfulness
    # 是「判分器」算出来的，换判分器等于换尺子，历史分数立刻不可比。
    # 所以判分模型单独配，不填就回退到 llm_model（老行为）。
    judge_model: str | None = None
    # 判分要稳定复现，默认 0；不填则沿用 llm_temperature（兼容历史口径）
    judge_temperature: float | None = None

    # JWT 签名密钥。HS256 是「对称签名」：签和验用同一把钥匙。
    # 所以这把钥匙一旦泄露，任何人都能伪造任意用户的 token —— 必须当密码对待。
    jwt_secret: SecretStr
    # token 有效期（分钟）。JWT 无法撤销，有效期就是唯一的安全边。
    jwt_expire_minutes: int = Field(default=120, ge=1)

    # 公开注册开关，默认关。
    # 理由：单租户自用阶段，多一个公开写入口没有收益，只有被人刷账号的成本。
    # 演示/多用户时用 ALLOW_SIGNUP=true 打开（注意同时要考虑限流）。
    allow_signup: bool = False

    # MCP 只读工具层（2026-12-05）：关闭时不改变现有行为
    mcp_enabled: bool = False
    # 不要在代码里写死 localhost：本地/容器/远程不同环境由 MCP_URL 提供
    mcp_url: str | None = None
    mcp_timeout_seconds: float = 5.0
    mcp_fallback: bool = True

    @model_validator(mode="after")
    def _fill_judge_defaults(self) -> "Settings":
        if not (self.judge_model or "").strip():
            self.judge_model = self.llm_model
        if self.judge_temperature is None:
            self.judge_temperature = self.llm_temperature
        return self


class RagSettings(BaseSettings):
    """RAG 专属配置，通过 RAG_ 前缀的环境变量覆盖。"""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_prefix="RAG_",
        extra="ignore",
    )

    embedding_model: str
    corpus_dir: Path | None = None
    max_chunk_tokens: int = Field(default=400, ge=100)
    min_chunk_tokens: int = Field(default=60, ge=1)
    slide_min_chunk_tokens: int = Field(default=1, ge=1)
    min_chunk_body_budget_tokens: int = Field(default=100, ge=1)
    embed_concurrency: int = Field(default=5, ge=1)
    embed_max_attempts: int = Field(default=3, ge=1)
    db_insert_batch_size: int = Field(default=500, ge=1)
    # 1 = 旧路径（代码先检索、再进图）；0 = 模型自己调工具。
    # 放进 Settings 而不是 os.getenv：改 .env 不用重启，且一个进程里能跑 A/B。
    prepass: bool = True

    @model_validator(mode="after")
    def validate_chunk_token_limits(self) -> "RagSettings":
        if self.min_chunk_tokens > self.max_chunk_tokens:
            raise ValueError("RAG_MIN_CHUNK_TOKENS must not exceed RAG_MAX_CHUNK_TOKENS")
        if self.slide_min_chunk_tokens > self.max_chunk_tokens:
            raise ValueError(
                "RAG_SLIDE_MIN_CHUNK_TOKENS must not exceed RAG_MAX_CHUNK_TOKENS"
            )
        if self.min_chunk_body_budget_tokens > self.max_chunk_tokens:
            raise ValueError(
                "RAG_MIN_CHUNK_BODY_BUDGET_TOKENS must not exceed "
                "RAG_MAX_CHUNK_TOKENS"
            )
        return self


class AgentSettings(BaseSettings):
    """多轮上下文的压缩预算（AGENT_ 前缀）。

    ⚠️ 2026-11-30：**不按窗口比例触发**。
    `deepseek-v4.1-flash-1017` 是 1M 窗口，按 80% 触发意味着摘要调用一次读 800K，
    又慢又贵；而 TPM 只有 1.2M token/分钟，一轮又可能调 4~8 次模型。
    所以预算按"每轮要发几次、每次多大"来定，默认 200K（约 1/5 窗口）。
    """

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_prefix="AGENT_",
        extra="ignore",
    )

    # 历史 token 超过它就压。按 cl100k 近似数，留了余量。
    history_max_tokens: int = Field(default=200_000, ge=4_000)
    # 压缩时保留最近几轮原文（一轮 = 一条 HumanMessage 到下一个 HumanMessage 之前）。
    # 一轮带工具可能是 4~6 条消息，所以按"轮"比按"条"可控。
    history_keep_turns: int = Field(default=4, ge=1)
    # 摘要本身的上限：摘要会跨轮滚动，不封顶会越滚越长，等于换个地方膨胀。
    history_summary_max_chars: int = Field(default=1200, ge=200)

    # —— 多智能体最小版（2026-12-08）——
    # 默认关闭：打开后图里多走 planner / reviewer 两个节点（节点始终注册，flag 只决定是否空转）。
    # 关着的时候是"单 Agent 原样"，用来做 A/B 与"不回归"的对照。
    multi_agent_enabled: bool = Field(default=False)
    # reviewer 打回后最多再修几次。1 = 只修一轮，避免"改-审-改"无限循环。
    review_max_rounds: int = Field(default=1, ge=0, le=2)


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_rag_settings() -> RagSettings:
    return RagSettings()


@lru_cache
def get_agent_settings() -> AgentSettings:
    return AgentSettings()
