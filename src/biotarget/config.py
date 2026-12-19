"""Application settings loaded from environment variables and `.env`."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM configuration (required for live synthesis & planning)
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float | None = None
    llm_timeout_seconds: float = 90.0

    # Production storage & broker (Docker Compose: PostgreSQL 16 + Redis 7)
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'biotarget.db').as_posix()}"
    redis_url: str = ""

    # External biomedical APIs
    ncbi_email: str = ""
    ncbi_api_key: str = ""
    http_timeout_seconds: float = 25.0

    # Server
    app_host: str = "127.0.0.1"
    app_port: int = 18100

    @field_validator("llm_temperature", mode="before")
    @classmethod
    def _empty_temp_to_none(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("llm_timeout_seconds", "http_timeout_seconds", mode="before")
    @classmethod
    def _empty_timeout_default(cls, value: object, info) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return 90.0 if info.field_name == "llm_timeout_seconds" else 25.0
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
