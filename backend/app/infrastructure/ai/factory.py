"""Builds the configured provider. This is the only place that chooses one."""

from __future__ import annotations

import httpx

from app.infrastructure.ai.config import AIMode, AISettings
from app.infrastructure.ai.gemini_provider import GeminiProvider
from app.infrastructure.ai.ports import ExtractionPort
from app.infrastructure.ai.replay_provider import ReplayProvider


def build_extractor(settings: AISettings, client: httpx.AsyncClient) -> ExtractionPort:
    if settings.ai_mode is AIMode.REPLAY:
        assert settings.replay_dir is not None
        return ReplayProvider(settings.replay_dir, app_env=settings.app_env)
    assert settings.gemini_api_key is not None and settings.gemini_model is not None
    return GeminiProvider(
        api_key=settings.gemini_api_key, model_id=settings.gemini_model, client=client
    )
