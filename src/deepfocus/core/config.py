from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[3]

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")

    env: Literal["dev", "prod"] = "dev"
    database_url: str
    llm_api_key: SecretStr
    llm_base_url: str
    llm_model: str
    log_level: str = "INFO"
    llm_temperature: float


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


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_rag_settings() -> RagSettings:
    return RagSettings()
