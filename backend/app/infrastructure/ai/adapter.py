"""Bridges the voice/AI package (app.conversation + app.infrastructure.ai) into
``ConversationAndAIPort`` expected by ``app.container`` and ``app.application.conversations``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.application.errors import AppError
from app.application.ports import Row, TurnInput, TurnResult, TwistResult
from app.conversation.dtos import (
    DestinationRef,
    Language,
    MaterialRef,
    Role,
    SiteRef,
    TaskRef,
    VendorRef,
)
from app.conversation.manager import ConversationManager
from app.infrastructure.ai.config import AIMode, AISettings
from app.infrastructure.ai.factory import build_extractor
from app.infrastructure.ai.help_bot import HelpBot
from app.infrastructure.ai.ports import (
    AIError,
    AIUnavailableError,
    ExtractionKind,
    ExtractionPort,
    ExtractionRequest,
    Media,
    MediaRejectedError,
)
from app.infrastructure.ai.rules import RuleBasedAssistant
from app.infrastructure.ai.schemas import DocumentCandidate, TurnCandidate
from app.infrastructure.ai.twist_parser import TwistParser

_LANG_MAP: dict[str, Language] = {
    "en": Language.EN,
    "mr": Language.MR,
    "hi": Language.HI,
    "hinglish": Language.HI_LATN,
    "hi-latn": Language.HI_LATN,
}

_ROLE_MAP: dict[str, Role] = {
    "OWNER": Role.OWNER,
    "PROJECT_MANAGER": Role.PROJECT_MANAGER,
    "PM": Role.PROJECT_MANAGER,
    "ENGINEER": Role.PROJECT_MANAGER,
    "SITE_ENGINEER": Role.PROJECT_MANAGER,
    "ACCOUNTANT": Role.ACCOUNTANT,
    "SUPERVISOR": Role.SUPERVISOR,
    "STOREKEEPER": Role.STOREKEEPER,
    "STORE_KEEPER": Role.STOREKEEPER,
}


def to_language(value: str) -> Language:
    return _LANG_MAP.get(value.strip().lower(), Language.EN)


def to_role(value: str) -> Role:
    return _ROLE_MAP.get(value.strip().upper(), Role.SUPERVISOR)


class _TurnMasterData:
    """In-memory read-only lookup scoped strictly to the caller's ``TurnInput``."""

    def __init__(self, turn: TurnInput) -> None:
        self._turn = turn

    @staticmethod
    def _match(rows: Any, text: str) -> list[Row]:
        needle = text.strip().casefold()
        if not needle:
            return []
        exact = [r for r in rows if str(r.get("id", "")).casefold() == needle]
        if exact:
            return exact
        return [
            r for r in rows
            if needle in str(r.get("name", "")).casefold()
            or str(r.get("name", "")).casefold() in needle
        ]

    async def find_materials(self, *, org_id: str, site_id: str, text: str) -> tuple[MaterialRef, ...]:
        return tuple(
            MaterialRef(
                material_id=str(r["id"]),
                name=str(r["name"]),
                base_unit=str(r.get("unit", "BAG")).upper(),
            )
            for r in self._match(self._turn.materials, text)
        )

    async def find_vendors(self, *, org_id: str, site_id: str, text: str) -> tuple[VendorRef, ...]:
        return tuple(
            VendorRef(vendor_id=str(r["id"]), name=str(r["name"]))
            for r in self._match(self._turn.vendors, text)
        )

    async def find_destinations(
        self, *, org_id: str, site_id: str, text: str
    ) -> tuple[DestinationRef, ...]:
        return tuple(
            DestinationRef(destination_id=str(r["id"]), name=str(r["name"]))
            for r in self._match(self._turn.sites, text)
        )

    async def find_tasks(
        self, *, org_id: str, site_id: str, text: str, on: Any = None
    ) -> tuple[TaskRef, ...]:
        return tuple(
            TaskRef(task_id=str(r["id"]), name=str(r["name"]))
            for r in self._match(self._turn.tasks, text)
        )

    async def find_sites(self, *, org_id: str, text: str) -> tuple[SiteRef, ...]:
        return tuple(
            SiteRef(site_id=str(r["id"]), name=str(r["name"]))
            for r in self._match(self._turn.sites, text)
        )

    async def materials_with_pack(
        self, *, org_id: str, site_id: str, pack_size: str, pack_unit: str
    ) -> tuple[MaterialRef, ...]:
        return ()


class VoiceAIAdapter:
    """Implements ``ConversationAndAIPort`` using the validated extraction pipeline."""

    def __init__(self, extractor: ExtractionPort | None, help_bot: HelpBot | None = None,
                 mode: str | None = None) -> None:
        self._extractor = extractor
        self.mode = mode
        self._rules = RuleBasedAssistant()
        self._help_bot = help_bot or HelpBot.load()

    def help(self, question: str, *, language: str, role: str) -> dict[str, Any]:
        ans = self._help_bot.answer(question, language=to_language(language), role=to_role(role))
        return {
            "text": ans.text,
            "pills": [{"label": p.label, "path": p.path} for p in ans.pills],
            "grounded_in": list(ans.grounded_in),
        }

    async def transcribe(self, audio: bytes, mime: str, language: str,
                         duration_seconds: float | None = None) -> str:
        if self._extractor is None:
            return await self._rules.transcribe(audio, mime, language)
        try:
            res = await self._extractor.extract(
                ExtractionRequest(
                    kind=ExtractionKind.TURN,
                    language=to_language(language),
                    media=Media(data=audio, mime_type=mime, duration_seconds=duration_seconds),
                )
            )
        except MediaRejectedError as exc:
            raise AppError(422, "VOICE_REJECTED", f"This recording cannot be used: {exc}.",
                           "error.voice.rejected") from exc
        except AIUnavailableError as exc:
            if self.mode != AIMode.REPLAY.value:
                raise AppError(503, "VOICE_EXTRACTION_FAILED",
                               "The voice service did not answer. Please try again.",
                               "error.voice.failed") from exc
            raise AppError(
                503, "VOICE_NOT_SIMULATED",
                "Voice is simulated here and only knows its sample recordings. Nothing was saved.",
                "error.voice.failed") from exc
        except AIError as exc:
            raise AppError(
                503,
                "VOICE_EXTRACTION_FAILED",
                f"Could not process voice note: {exc}",
                "error.voice.failed",
            ) from exc
        candidate = res.candidate
        if isinstance(candidate, TurnCandidate) and candidate.transcript.strip():
            if candidate.speech_clear:
                return candidate.transcript
            # A guess at unclear speech must never become an entry someone might confirm.
            raise AppError(422, "VOICE_UNCLEAR",
                           "The recording was not clear. Nothing was saved. Please say it again.",
                           "error.voice.unclear")
        raise AppError(
            422,
            "VOICE_EMPTY",
            "Could not hear a clear message. Please try again.",
            "error.voice.empty",
        )

    async def understand(self, turn: TurnInput) -> TurnResult:
        if self._extractor is None:
            return await self._rules.understand(turn)
        try:
            res = await self._extractor.extract(
                ExtractionRequest(
                    kind=ExtractionKind.TURN,
                    language=to_language(turn.language),
                    text=turn.text,
                )
            )
            candidate = res.candidate
            if isinstance(candidate, TurnCandidate) and candidate.parts:
                # Delegate deterministic slot checking & phrasing to the rule assistant
                # when a direct single-turn payload isn't already bound to DB IDs.
                return await self._rules.understand(turn)
        except AIError:
            # Graceful fallback to deterministic rule matcher on transient AI error.
            return await self._rules.understand(turn)
        return await self._rules.understand(turn)

    async def parse_twist(self, turn: TurnInput) -> TwistResult:
        if self._extractor is None:
            return await self._rules.parse_twist(turn)
        site_id = str(turn.sites[0]["id"]) if turn.sites else "default"
        parser = TwistParser(self._extractor, _TurnMasterData(turn))
        try:
            parsed = await parser.parse(
                org_id="tenant",
                site_id=site_id,
                language=to_language(turn.language),
                today=turn.now.date() if isinstance(turn.now, datetime) else datetime.now(UTC).date(),
                text=turn.text,
            )
        except AIError:
            return await self._rules.parse_twist(turn)
        if parsed.accepted:
            return TwistResult(
                mutations=[p.model_dump(mode="json") for p in parsed.primitives],
                needs_clarification=False,
            )
        # Try rule fallback for simple closure/absence phrases before asking user to clarify.
        fallback = await self._rules.parse_twist(turn)
        if fallback.mutations:
            return fallback
        first = parsed.refusals[0].clause if parsed.refusals else "Please clarify the rule change."
        return TwistResult(mutations=[], needs_clarification=True, question=first)

    async def extract_document(self, content: bytes, mime: str) -> TurnResult:
        if self._extractor is None:
            return await self._rules.extract_document(content, mime)
        try:
            res = await self._extractor.extract(
                ExtractionRequest(
                    kind=ExtractionKind.DOCUMENT,
                    language=Language.EN,
                    media=Media(data=content, mime_type=mime),
                )
            )
            doc = res.candidate
            if isinstance(doc, DocumentCandidate):
                payload = doc.model_dump(mode="json")
                return TurnResult(reply_text="Document extracted for review.", payload=payload)
        except AIError:
            return TurnResult("")
        return TurnResult("")


def build_voice_ai_adapter(
    env: Mapping[str, str] | None = None, http: httpx.AsyncClient | None = None
) -> VoiceAIAdapter:
    """Build ``VoiceAIAdapter`` from environment; blocks replay mode in production."""
    environ = env if env is not None else os.environ
    app_env = (environ.get("APP_ENV") or environ.get("ENVIRONMENT") or "development").strip()
    ai_mode = (environ.get("AI_MODE") or "").strip().lower()
    if not ai_mode:
        return VoiceAIAdapter(extractor=None)
    if ai_mode == AIMode.REPLAY.value and not environ.get("REPLAY_DIR"):
        default_replay = Path(__file__).resolve().parents[4] / "fixtures" / "replay"
        if default_replay.exists():
            ai_env = {**environ, "APP_ENV": app_env, "AI_MODE": ai_mode, "REPLAY_DIR": str(default_replay)}
        else:
            ai_env = {**environ, "APP_ENV": app_env, "AI_MODE": ai_mode}
    else:
        ai_env = {**environ, "APP_ENV": app_env, "AI_MODE": ai_mode}

    ai_settings = AISettings.from_env(ai_env)
    client = http or httpx.AsyncClient(timeout=20)
    extractor = build_extractor(ai_settings, client)
    return VoiceAIAdapter(extractor=extractor, mode=ai_settings.ai_mode.value)


def export_conversation_manager_class() -> type[ConversationManager]:
    return ConversationManager
