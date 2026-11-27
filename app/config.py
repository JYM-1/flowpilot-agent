from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "FlowPilot"
    environment: str = "development"
    log_level: str = "INFO"

    database_url: str = "sqlite+aiosqlite:///./data/app.db"
    checkpoint_backend: Literal["auto", "memory", "sqlite", "postgres"] = "auto"
    checkpoint_sqlite_path: str = "./data/checkpoints.db"

    redis_url: str | None = None
    redis_lock_ttl_seconds: int = 60

    llm_mode: Literal["mock", "openai", "anthropic"] = Field(
        default="mock",
        validation_alias=AliasChoices("LLM_MODE", "FOUNDRY_LLM_PROVIDER"),
    )
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: str | None = None
    anthropic_base_url: str = Field(
        default="https://api.anthropic.com",
        validation_alias=AliasChoices(
            "ANTHROPIC_BASE_URL",
            "FOUNDRY_ANTHROPIC_BASE_URL",
        ),
    )
    anthropic_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ANTHROPIC_API_KEY",
            "FOUNDRY_ANTHROPIC_API_KEY",
        ),
    )
    anthropic_model: str = Field(
        default="claude-sonnet-5",
        validation_alias=AliasChoices(
            "ANTHROPIC_MODEL",
            "FOUNDRY_ANTHROPIC_MODEL",
        ),
    )
    planner_model: str = "mock-strong"
    reviewer_model: str = "mock-cheap"
    summarizer_model: str = "mock-cheap"
    fallback_model: str = "mock-cheap"
    llm_timeout_seconds: float = Field(
        default=20.0,
        validation_alias=AliasChoices(
            "LLM_TIMEOUT_SECONDS",
            "FOUNDRY_LLM_TIMEOUT_S",
        ),
    )

    tool_latency_ms: int = 30
    tool_timeout_seconds: float = 2.0
    retry_max_attempts: int = 3
    retry_base_delay_seconds: float = 0.2
    require_high_risk_approval: bool = True
    max_goal_length: int = 2000
    cors_origins: str = "*"

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip() for origin in self.cors_origins.split(",") if origin.strip()
        ]

    def resolved_checkpoint_backend(self) -> str:
        if self.checkpoint_backend != "auto":
            return self.checkpoint_backend
        return "postgres" if self.database_url.startswith("postgresql") else "sqlite"

    def checkpoint_postgres_dsn(self) -> str:
        dsn = self.database_url
        for prefix in (
            "postgresql+asyncpg://",
            "postgresql+psycopg://",
            "postgresql+psycopg2://",
        ):
            if dsn.startswith(prefix):
                return "postgresql://" + dsn[len(prefix) :]
        return dsn
