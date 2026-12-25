"""AI settings from the environment. No model, key or voice has a default."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import SecretStr, model_validator

from app.infrastructure.ai.schemas import AIModel


class AIMode(StrEnum):
    LIVE = "live"
    REPLAY = "replay"


class TTSProvider(StrEnum):
    NONE = "none"
    BROWSER = "browser"
    GEMINI = "gemini"


class AISettings(AIModel):
    app_env: str
    ai_mode: AIMode
    gemini_api_key: SecretStr | None = None
    gemini_model: str | None = None
    tts_provider: TTSProvider = TTSProvider.NONE
    tts_api_key: SecretStr | None = None
    tts_model: str | None = None
    tts_voice: str | None = None
    replay_dir: Path | None = None

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() in {"production", "prod"}

    @model_validator(mode="after")
    def _is_usable(self) -> Self:
        if self.ai_mode is AIMode.REPLAY and self.is_production:
            raise ValueError("AI_MODE=replay is blocked in production")
        if self.ai_mode is AIMode.LIVE and not (self.gemini_api_key and self.gemini_model):
            raise ValueError("AI_MODE=live needs GEMINI_API_KEY and GEMINI_MODEL")
        if self.ai_mode is AIMode.REPLAY and self.replay_dir is None:
            raise ValueError("AI_MODE=replay needs REPLAY_DIR")
        if self.tts_provider is TTSProvider.GEMINI and not (
            self.tts_api_key and self.tts_model and self.tts_voice
        ):
            raise ValueError("TTS_PROVIDER=gemini needs TTS_API_KEY, TTS_MODEL and TTS_VOICE")
        return self

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Self:
        names = {
            "app_env": "APP_ENV",
            "ai_mode": "AI_MODE",
            "gemini_api_key": "GEMINI_API_KEY",
            "gemini_model": "GEMINI_MODEL",
            "tts_provider": "TTS_PROVIDER",
            "tts_api_key": "TTS_API_KEY",
            "tts_model": "TTS_MODEL",
            "tts_voice": "TTS_VOICE",
            "replay_dir": "REPLAY_DIR",
        }
        present = {f: env[n].strip() for f, n in names.items() if env.get(n, "").strip()}
        # An unset APP_ENV must not quietly unlock replay mode.
        missing = [names[f] for f in ("app_env", "ai_mode") if f not in present]
        if missing:
            raise ValueError(f"missing required configuration: {', '.join(missing)}")
        return cls.model_validate(present)
