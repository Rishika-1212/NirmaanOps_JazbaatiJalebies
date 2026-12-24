"""Unified settings from environment variables, validated once at startup.

Accepts both the deployment scaffold env names (APP_ENV, JWT_SIGNING_KEY, CORS_ORIGINS,
WA_*, LOCAL_MEDIA_ROOT) and backend test aliases (ENVIRONMENT, JWT_SECRET, CORS_ALLOWED_ORIGINS,
WHATSAPP_*, LOCAL_STORAGE_DIR). Never permits replay mode or simulator in production.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from app.infrastructure.auth.security import AuthSettings

R2_VARS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")


def _first(env: Mapping[str, str], *names: str, default: str = "") -> str:
    for name in names:
        val = env.get(name)
        if val is not None and val.strip() != "":
            return val.strip()
    return default


@dataclass(frozen=True, slots=True)
class Settings:
    environment: Literal["development", "test", "production"]
    database_url: str = field(repr=False)
    redis_url: str = field(repr=False)
    frontend_url: str
    cors_origins: tuple[str, ...]
    cookie_secure: bool
    cookie_samesite: Literal["strict", "lax", "none"]
    rate_limit_per_minute: int
    auth_rate_limit_per_minute: int
    log_level: str
    auth: AuthSettings
    public_api_url: str
    storage: Literal["local", "r2"]
    local_storage_dir: Path
    r2: tuple[str, ...] = field(repr=False, default=())
    whatsapp_verify_token: str | None = field(repr=False, default=None)
    whatsapp_app_secret: str | None = field(repr=False, default=None)
    whatsapp_phone_number_id: str | None = None
    whatsapp_token: str | None = field(repr=False, default=None)
    wa_simulator_enabled: bool = False
    ai_mode: str = ""
    ai_adapter: str | None = None
    confirm_ttl_seconds: int = 120
    clarify_ttl_seconds: int = 600
    contracts_dir: Path = Path("/contracts")

    @property
    def production(self) -> bool:
        return self.environment == "production"

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        database_url_raw = _first(env, "DATABASE_URL")
        redis_url_raw = _first(env, "REDIS_URL")
        jwt_secret = _first(env, "JWT_SIGNING_KEY", "JWT_SECRET")
        cors_raw = _first(env, "CORS_ORIGINS", "CORS_ALLOWED_ORIGINS")

        missing = [
            label for label, val in (
                ("DATABASE_URL", database_url_raw),
                ("REDIS_URL", redis_url_raw),
                ("JWT_SIGNING_KEY / JWT_SECRET", jwt_secret),
                ("CORS_ORIGINS / CORS_ALLOWED_ORIGINS", cors_raw),
            ) if not val
        ]
        if missing:
            raise RuntimeError(f"Missing required environment variables: {', '.join(missing)}")

        environment = _first(env, "APP_ENV", "ENVIRONMENT", default="production").lower()
        if environment not in ("development", "test", "production"):
            raise RuntimeError("APP_ENV / ENVIRONMENT must be development, test or production")
        production = environment == "production"

        ai_mode = _first(env, "AI_MODE").lower()
        wa_sim_raw = _first(env, "WA_SIMULATOR_ENABLED", default="false" if production else "true").lower()
        wa_simulator_enabled = wa_sim_raw in ("true", "1", "yes", "on")

        if production:
            if ai_mode == "replay":
                raise RuntimeError("AI_MODE=replay is not allowed in production")
            if wa_simulator_enabled:
                raise RuntimeError("WA_SIMULATOR_ENABLED=true is not allowed in production")

        origins = _origins(cors_raw, production)
        frontend_url = _first(env, "FRONTEND_URL", default=origins[0]).rstrip("/")
        if frontend_url not in origins:
            raise RuntimeError("FRONTEND_URL must be one of CORS_ORIGINS")

        secure_default = "true" if production else "false"
        secure = _first(env, "COOKIE_SECURE", default=secure_default).lower() != "false"
        samesite = _first(env, "COOKIE_SAMESITE", default="strict" if production else "lax").lower()
        if samesite not in ("strict", "lax", "none"):
            raise RuntimeError("COOKIE_SAMESITE must be strict, lax or none")
        if not secure and (production or samesite == "none"):
            raise RuntimeError(
                "COOKIE_SECURE=false is not allowed in production or with COOKIE_SAMESITE=none")

        storage = _first(env, "STORAGE_BACKEND", default="r2" if production else "local").lower()
        if storage not in ("local", "r2"):
            raise RuntimeError("STORAGE_BACKEND must be local or r2")
        r2 = (
            _first(env, "R2_ACCOUNT_ID", "R2_ENDPOINT"),
            _first(env, "R2_ACCESS_KEY_ID"),
            _first(env, "R2_SECRET_ACCESS_KEY"),
            _first(env, "R2_BUCKET"),
        )
        if storage == "r2" and not all(r2):
            raise RuntimeError("STORAGE_BACKEND=r2 requires R2_ENDPOINT/R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, and R2_BUCKET")

        auth = AuthSettings(
            jwt_secret=jwt_secret,
            google_client_id=_first(env, "GOOGLE_CLIENT_ID") or None,
            google_client_secret=_first(env, "GOOGLE_CLIENT_SECRET") or None,
            google_redirect_uri=_first(env, "GOOGLE_REDIRECT_URI") or None,
        )

        # Normalize to asyncpg driver for production & async SQLAlchemy consistency.
        normalized_db_url = re.sub(
            r"^postgres(ql)?(\+\w+)?://", "postgresql+asyncpg://", database_url_raw
        )

        contracts_default = Path(__file__).resolve().parents[2] / "contracts"
        contracts_dir = Path(_first(env, "CONTRACTS_DIR", default=str(contracts_default)))

        return cls(
            environment=cast(Any, environment),
            database_url=normalized_db_url,
            redis_url=redis_url_raw,
            frontend_url=frontend_url,
            cors_origins=origins,
            cookie_secure=secure,
            cookie_samesite=cast(Any, samesite),
            rate_limit_per_minute=int(_first(env, "RATE_LIMIT_PER_MINUTE", default="600")),
            auth_rate_limit_per_minute=int(_first(env, "AUTH_RATE_LIMIT_PER_MINUTE", default="20")),
            log_level=_first(env, "LOG_LEVEL", default="INFO").upper(),
            auth=auth,
            public_api_url=_first(env, "PUBLIC_API_URL", "NEXT_PUBLIC_API_URL", default=frontend_url).rstrip("/"),
            storage=cast(Any, storage),
            local_storage_dir=Path(_first(env, "LOCAL_MEDIA_ROOT", "LOCAL_STORAGE_DIR", default="var/uploads")),
            r2=r2,
            whatsapp_verify_token=_first(env, "WA_VERIFY_TOKEN", "WHATSAPP_VERIFY_TOKEN") or None,
            whatsapp_app_secret=_first(env, "WA_APP_SECRET", "WHATSAPP_APP_SECRET") or None,
            whatsapp_phone_number_id=_first(env, "WA_PHONE_NUMBER_ID", "WHATSAPP_PHONE_NUMBER_ID") or None,
            whatsapp_token=_first(env, "WA_ACCESS_TOKEN", "WHATSAPP_TOKEN") or None,
            wa_simulator_enabled=wa_simulator_enabled,
            ai_mode=ai_mode,
            ai_adapter=_first(env, "AI_ADAPTER") or None,
            confirm_ttl_seconds=int(_first(env, "CONFIRM_TTL_SECONDS", default="120")),
            clarify_ttl_seconds=int(_first(env, "CLARIFY_TTL_SECONDS", default="600")),
            contracts_dir=contracts_dir,
        )


def _origins(value: str, production: bool) -> tuple[str, ...]:
    origins = tuple(o.strip() for o in value.split(",") if o.strip())
    for origin in origins:
        parts = urlsplit(origin)
        if (parts.scheme not in ("http", "https") or not parts.netloc or "*" in origin
                or f"{parts.scheme}://{parts.netloc}" != origin):
            raise RuntimeError(f"CORS_ORIGINS has an invalid origin: {origin!r}")
        if production and parts.scheme != "https":
            raise RuntimeError("CORS_ORIGINS must use https in production")
    if not origins:
        raise RuntimeError("CORS_ORIGINS must name at least one origin")
    return origins
