from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Literal
from pydantic import SecretStr
from functools import lru_cache
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR /".env", extra="ignore")

    env: Literal["dev", "prod"] = "dev"
    database_url: str
    llm_api_key: SecretStr
    llm_base_url: str
    llm_model: str
    log_level: str="INFO"
    llm_temperature: float

@lru_cache
def get_settings() -> Settings:
    return Settings()
