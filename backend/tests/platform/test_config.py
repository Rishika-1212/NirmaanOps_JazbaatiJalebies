from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings

BASE = {
    "app_env": "development",
    "cors_origins": "http://localhost, http://localhost:3000",
    "contracts_dir": "/contracts",
    "database_url": "postgresql+asyncpg://app_user:x@db/n",
    "redis_url": "redis://redis",
    "jwt_signing_key": "k",
    "local_media_root": "/media",
    "ai_mode": "replay",
    "wa_simulator_enabled": True,
}
PRODUCTION = BASE | {
    "app_env": "production",
    "cors_origins": "https://ops.acme.in",
    "jwt_signing_key": "f3b8c1d07a9e4265b0c7d8e9a1f2b3c4d5e6f708",
    "ai_mode": "live",
    "gemini_api_key": "k",
    "gemini_model": "m",
    "wa_simulator_enabled": False,
    "wa_phone_number_id": "1",
    "wa_access_token": "t",
    "wa_app_secret": "s",
    "wa_verify_token": "v",
}


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def test_development_needs_no_external_accounts() -> None:
    settings = Settings(**BASE)
    assert settings.cors_origins == ["http://localhost", "http://localhost:3000"]


def test_valid_production_settings_load() -> None:
    assert Settings(**PRODUCTION).is_production


@pytest.mark.safety
@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"ai_mode": "replay"}, "AI_MODE=replay"),
        ({"wa_simulator_enabled": True}, "WA_SIMULATOR_ENABLED=true"),
        ({"jwt_signing_key": "short"}, "JWT_SIGNING_KEY is weak"),
        ({"jwt_signing_key": "changeme-changeme-changeme-changeme-x"}, "JWT_SIGNING_KEY is weak"),
        ({"gemini_api_key": None}, "GEMINI_API_KEY is required"),
        ({"wa_app_secret": None}, "WA_APP_SECRET is required"),
        ({"cors_origins": "*"}, "CORS_ORIGINS"),
        ({"cors_origins": "http://localhost"}, "CORS_ORIGINS"),
        ({"database_url": "postgresql+asyncpg://migration_owner:x@db/n"}, "app_user"),
        ({"storage_backend": "r2"}, "R2_BUCKET is required"),
        ({"google_client_id": "id"}, "GOOGLE_CLIENT_SECRET is required"),
    ],
)
def test_unsafe_production_settings_are_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Settings(**(PRODUCTION | change))


def test_errors_do_not_reveal_secrets() -> None:
    with pytest.raises(ValidationError) as caught:
        Settings(**(PRODUCTION | {"database_url": "mysql://u:hunter2@db/n"}))
    assert "hunter2" not in str(caught.value)
