"""Validated application configuration loaded from the project-root environment file."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.agent_limits import MAX_AGENT_TOOL_ROUNDS

PROJECT_ROOT = Path(__file__).resolve().parents[2]

PositiveInteger = Annotated[int, Field(gt=0)]


class Settings(BaseSettings):
    """Keep configuration validated and secrets redacted in representations and errors."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr
    test_database_url: SecretStr | None = None
    jwt_secret: SecretStr
    jwt_expiry_minutes: PositiveInteger
    auth_cookie_secure: bool = False
    evidence_dir: Path
    payment_service_url: str
    shipping_service_url: str
    ticketing_service_url: str
    provider_timeout_seconds: PositiveInteger

    backend_port: PositiveInteger = 8000
    llm_provider: str | None = None
    groq_api_key: SecretStr | None = None
    llm_model: str | None = None
    embedding_provider: str | None = None
    nvidia_api_key: SecretStr | None = None
    embedding_model: str | None = None
    max_workflow_steps: PositiveInteger = 25
    workflow_max_request_time_seconds: PositiveInteger = 10
    max_model_calls_per_run: PositiveInteger = 8
    max_agent_tool_rounds: Annotated[int, Field(ge=1, le=MAX_AGENT_TOOL_ROUNDS)] = (
        MAX_AGENT_TOOL_ROUNDS
    )
    max_retries: Annotated[int, Field(ge=0, le=3)] = 2
    llm_max_output_tokens: Annotated[int, Field(gt=0, le=2000)] = 2000
    llm_tokens_per_minute: Annotated[int, Field(gt=0, le=8000)] = 8000
    llm_max_retry_after_seconds: PositiveInteger = 30
    poll_interval_hint_seconds: PositiveInteger = 4

    @field_validator("database_url")
    @classmethod
    def database_url_uses_postgresql(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql"):
            raise ValueError("DATABASE_URL must start with postgresql")
        return value

    @field_validator("jwt_secret")
    @classmethod
    def jwt_secret_is_safe(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 characters")
        if "change_me" in secret.casefold():
            raise ValueError("JWT_SECRET must not contain CHANGE_ME")
        return value


@lru_cache
def get_settings() -> Settings:
    """Load and cache validated settings for the running process."""
    # I load these required values from the environment, which static analysis cannot inspect.
    return Settings()  # type: ignore[call-arg]
