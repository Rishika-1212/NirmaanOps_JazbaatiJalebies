"""Application settings, read from the environment and validated once at startup.

A misconfigured production process must not start: every rule that deploy.sh checks is
repeated here, because Cloud Run and plain `docker compose up` never run deploy.sh.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

AppEnv = Literal["development", "test", "production"]

MIN_SIGNING_KEY_LENGTH = 32
_GUESSABLE = re.compile(
    r"change[-_]?me|password|secret|example|placeholder|nirmaan|12345|qwerty|admin", re.IGNORECASE
)
_PRIVILEGED_ROLES = frozenset({"postgres", "migration_owner", "outbox_relay"})


def _require_asyncpg(url: SecretStr) -> SecretStr:
    try:
        driver = make_url(url.get_secret_value()).drivername
    except ArgumentError as exc:
        raise ValueError("is not a valid database URL") from exc
    if driver != "postgresql+asyncpg":
        raise ValueError("must start with postgresql+asyncpg://")
    return url


class _EnvSettings(BaseSettings):
    # Compose passes unset optional variables as empty strings; treat those as absent.
    model_config = SettingsConfigDict(
        env_ignore_empty=True, extra="ignore", frozen=True, hide_input_in_errors=True
    )


class MigrationSettings(_EnvSettings):
    """The migrate job gets this and nothing else."""

    migration_database_url: SecretStr

    _check_url = field_validator("migration_database_url")(_require_asyncpg)


class Settings(_EnvSettings):
    # Core
    app_env: AppEnv
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    cors_origins: Annotated[list[str], NoDecode]
    contracts_dir: Path

    # Data stores
    database_url: SecretStr
    outbox_database_url: SecretStr | None = None  # set for the worker only
    redis_url: SecretStr
    db_pool_size: int = Field(default=10, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)

    # Auth
    jwt_signing_key: SecretStr
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None

    # Media
    storage_backend: Literal["local", "r2"] = "local"
    local_media_root: Path | None = None
    r2_endpoint: str | None = None
    r2_bucket: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: SecretStr | None = None
    max_upload_mb: int = Field(default=25, ge=1)

    # AI and speech
    ai_mode: Literal["live", "replay"]
    gemini_api_key: SecretStr | None = None
    gemini_model: str | None = None
    tts_provider: Literal["none", "browser", "gemini_tts"] = "none"
    tts_api_key: SecretStr | None = None

    # WhatsApp
    wa_simulator_enabled: bool = False
    wa_phone_number_id: str | None = None
    wa_access_token: SecretStr | None = None
    wa_app_secret: SecretStr | None = None
    wa_verify_token: SecretStr | None = None

    # Conversation
    confirm_ttl_seconds: int = Field(default=120, ge=1)
    clarify_ttl_seconds: int = Field(default=600, ge=1)

    # Outbox relay
    outbox_poll_seconds: float = Field(default=2.0, gt=0)
    outbox_batch_size: int = Field(default=100, ge=1)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("database_url", "outbox_database_url")
    @classmethod
    def _check_database_urls(cls, value: SecretStr | None) -> SecretStr | None:
        return None if value is None else _require_asyncpg(value)

    @model_validator(mode="after")
    def _check_combinations(self) -> Self:
        problems = [*self._missing_values()]
        if self.is_production:
            problems += self._production_problems()
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def _missing_values(self) -> list[str]:
        needed: dict[str, list[str]] = {}
        if self.ai_mode == "live":
            needed["AI_MODE=live"] = ["gemini_api_key", "gemini_model"]
        if self.storage_backend == "r2":
            needed["STORAGE_BACKEND=r2"] = [
                "r2_endpoint",
                "r2_bucket",
                "r2_access_key_id",
                "r2_secret_access_key",
            ]
        else:
            needed["STORAGE_BACKEND=local"] = ["local_media_root"]
        if self.tts_provider == "gemini_tts":
            needed["TTS_PROVIDER=gemini_tts"] = ["tts_api_key"]
        if not self.wa_simulator_enabled:
            needed["WA_SIMULATOR_ENABLED=false"] = [
                "wa_phone_number_id",
                "wa_access_token",
                "wa_app_secret",
                "wa_verify_token",
            ]
        google = ["google_client_id", "google_client_secret", "google_redirect_uri"]
        if any(getattr(self, name) for name in google):
            needed["Google sign-in"] = google
        return [
            f"{name.upper()} is required for {reason}"
            for reason, names in needed.items()
            for name in names
            if not getattr(self, name)
        ]

    def _production_problems(self) -> list[str]:
        problems = []
        if self.ai_mode == "replay":
            problems.append("AI_MODE=replay is not allowed in production")
        if self.wa_simulator_enabled:
            problems.append("WA_SIMULATOR_ENABLED=true is not allowed in production")
        key = self.jwt_signing_key.get_secret_value()
        if len(key) < MIN_SIGNING_KEY_LENGTH or _GUESSABLE.search(key):
            problems.append("JWT_SIGNING_KEY is weak")
        if make_url(self.database_url.get_secret_value()).username in _PRIVILEGED_ROLES:
            problems.append("DATABASE_URL must use the app_user role")
        for origin in self.cors_origins:
            if origin == "*" or not origin.startswith("https://"):
                problems.append(f"CORS_ORIGINS must list exact https origins, not {origin}")
        if not self.cors_origins:
            problems.append("CORS_ORIGINS is empty")
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
