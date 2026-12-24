"""Speech output in three tiers.

1. A pre-recorded clip, for fixed phrases that have no variable parts.
2. Instructions for the browser's own ``SpeechSynthesis``.
3. Optional ``gemini_tts`` audio, when configured.

A plan is a list of things to try. Nothing here can report a read-back as
finished: only the phone knows that, and it tells
``ConversationManager.readback_complete``. If every tier fails the text stays on
screen, unconfirmed, and expires.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import wave
from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Final, Protocol

import httpx
from pydantic import SecretStr

from app.conversation.dtos import Language, StrictModel
from app.conversation.templates import PhraseKey, RenderedPhrase
from app.infrastructure.ai.config import AISettings, TTSProvider
from app.infrastructure.ai.gemini_provider import BASE_URL

logger = logging.getLogger(__name__)
TTS_TIMEOUT_SECONDS: Final = 8.0
PCM_RATE: Final = 24_000

# Fixed sentences only. Anything with a number or a name is synthesised, so a clip
# can never speak a different quantity from the one on screen.
PRERECORDED_KEYS: Final = frozenset(
    {
        PhraseKey.OUTCOME_COMMITTED,
        PhraseKey.OUTCOME_PENDING_SYNC,
        PhraseKey.OUTCOME_FAILED,
        PhraseKey.OUTCOME_UNKNOWN,
        PhraseKey.OUTCOME_CANCELLED,
        PhraseKey.OUTCOME_EXPIRED,
        PhraseKey.NEXT_PROMPT,
        PhraseKey.CONFIRM_UNCLEAR,
        PhraseKey.CONFIRM_WAIT_FOR_READBACK,
        PhraseKey.CONFIRM_SAY_CHANGE_AGAIN,
        PhraseKey.CLARIFY_MATERIAL,
        PhraseKey.CLARIFY_COUNT,
        PhraseKey.CLARIFY_PACK_SIZE,
        PhraseKey.CLARIFY_VENDOR,
        PhraseKey.CLARIFY_DESTINATION,
        PhraseKey.CLARIFY_TASK,
        PhraseKey.CLARIFY_DATE,
        PhraseKey.CLARIFY_NUMBER,
        PhraseKey.CLARIFY_BRASS,
        PhraseKey.CLARIFY_KEYPAD,
        PhraseKey.CLARIFY_PM_DRAFT,
        PhraseKey.REFUSE_FINANCE,
        PhraseKey.REFUSE_PERMISSION,
        PhraseKey.REFUSE_RULES,
        PhraseKey.ERROR_NOT_HEARD,
        PhraseKey.ERROR_TOO_LONG,
    }
)
# Hinglish is spoken by a Hindi voice.
_VOICE_LANGUAGE: Final[Mapping[Language, str]] = {
    Language.MR: "mr-IN",
    Language.HI: "hi-IN",
    Language.HI_LATN: "hi-IN",
    Language.EN: "en-IN",
}


class SpeechTier(StrEnum):
    PRERECORDED = "PRERECORDED"
    BROWSER = "BROWSER"
    GEMINI_TTS = "GEMINI_TTS"


class SpeechOption(StrictModel):
    tier: SpeechTier
    clip: str | None = None
    language_tag: str | None = None


class SpeechPlan(StrictModel):
    """Try ``options`` in order. ``text`` is always displayed as well."""

    text: str
    options: tuple[SpeechOption, ...]


class SynthesisResult(StrictModel):
    """Audio or a failure. Deliberately has no field that could mean "confirmed"."""

    wav: bytes | None = None
    error: str | None = None


class SynthesiserPort(Protocol):
    async def synthesise(self, text: str, language: Language) -> SynthesisResult: ...


def plan_speech(
    phrase: RenderedPhrase,
    *,
    clips: Mapping[str, str],
    cloud_tts_enabled: bool,
) -> SpeechPlan:
    """``clips`` maps ``"<phrase key>.<language>"`` to a clip that really exists."""
    options: list[SpeechOption] = []
    clip = clips.get(f"{phrase.key.value}.{phrase.language.value}")
    if clip and phrase.key in PRERECORDED_KEYS:
        options.append(SpeechOption(tier=SpeechTier.PRERECORDED, clip=clip))
    tag = _VOICE_LANGUAGE[phrase.language]
    options.append(SpeechOption(tier=SpeechTier.BROWSER, language_tag=tag))
    if cloud_tts_enabled:
        options.append(SpeechOption(tier=SpeechTier.GEMINI_TTS, language_tag=tag))
    return SpeechPlan(text=phrase.text, options=tuple(options))


class GeminiTTS:
    """Returns 16-bit mono WAV. Every failure is a result, never an exception."""

    def __init__(
        self, *, api_key: SecretStr, model_id: str, voice: str, client: httpx.AsyncClient
    ) -> None:
        self._api_key = api_key
        self._model_id = model_id.removeprefix("models/")
        self._voice = voice
        self._client = client

    async def synthesise(self, text: str, language: Language) -> SynthesisResult:
        speech = {
            "languageCode": _VOICE_LANGUAGE[language],
            "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self._voice}},
        }
        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": speech},
        }
        try:
            async with asyncio.timeout(TTS_TIMEOUT_SECONDS):
                response = await self._client.post(
                    f"{BASE_URL}/models/{self._model_id}:generateContent",
                    headers={"x-goog-api-key": self._api_key.get_secret_value()},
                    json=body,
                    timeout=TTS_TIMEOUT_SECONDS,
                )
            if response.status_code != 200:
                return self._failed(f"HTTP_{response.status_code}")
            part = response.json()["candidates"][0]["content"]["parts"][0]
            pcm = base64.b64decode(part["inlineData"]["data"], validate=True)
        except (TimeoutError, httpx.TransportError):
            return self._failed("UNREACHABLE")
        except (ValueError, KeyError, IndexError, TypeError):
            return self._failed("BAD_RESPONSE")
        if not pcm or len(pcm) % 2:
            return self._failed("BAD_AUDIO")
        return SynthesisResult(wav=_to_wav(pcm))

    @staticmethod
    def _failed(code: str) -> SynthesisResult:
        logger.warning("tts failed: %s", code)
        return SynthesisResult(error=code)


def _to_wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(PCM_RATE)
        writer.writeframes(pcm)
    return buffer.getvalue()


def build_synthesiser(settings: AISettings, client: httpx.AsyncClient) -> SynthesiserPort | None:
    if settings.tts_provider is TTSProvider.NONE:
        return None
    assert settings.tts_api_key and settings.tts_model and settings.tts_voice
    return GeminiTTS(
        api_key=settings.tts_api_key,
        model_id=settings.tts_model,
        voice=settings.tts_voice,
        client=client,
    )
