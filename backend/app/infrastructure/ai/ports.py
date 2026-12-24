"""The narrow AI boundary.

An adapter gets bytes or text and returns a validated candidate. It has no
database, tool, permission or command port, so nothing it reads can act.
"""

from __future__ import annotations

import hashlib
import io
import wave
from enum import StrEnum
from typing import Final, Protocol, Self, runtime_checkable

from pydantic import Field, model_validator

from app.conversation.dtos import Language
from app.infrastructure.ai.schemas import (
    SCHEMA_VERSION,
    AIModel,
    Candidate,
    DocumentCandidate,
    TurnCandidate,
    TwistPrimitiveBatch,
)

MAX_AUDIO_BYTES: Final = 2 * 1024 * 1024
MAX_AUDIO_SECONDS: Final = 30.0
MAX_DOCUMENT_BYTES: Final = 10 * 1024 * 1024
MAX_TEXT_CHARS: Final = 2000


class ExtractionKind(StrEnum):
    TURN = "TURN"
    DOCUMENT = "DOCUMENT"
    TWIST = "TWIST"


CANDIDATE_MODELS: Final[dict[ExtractionKind, type[Candidate]]] = {
    ExtractionKind.TURN: TurnCandidate,
    ExtractionKind.DOCUMENT: DocumentCandidate,
    ExtractionKind.TWIST: TwistPrimitiveBatch,
}


class AIError(Exception):
    """Base for every adapter failure. Callers ask again; they never assume."""


class MediaRejectedError(AIError):
    """The input is too large, too long or not what it claims to be."""


class MediaTooLongError(MediaRejectedError):
    """Over 30 seconds or 2 MB; the user can fix this by speaking for less time."""


class AIUnavailableError(AIError):
    """Timeout, rate limit, outage or refused request."""


class AIInvalidOutputError(AIError):
    """The reply did not match the schema, even after one repair attempt."""


class Media(AIModel):
    data: bytes = Field(min_length=1, repr=False)
    mime_type: str = Field(max_length=100)
    duration_seconds: float | None = Field(default=None, gt=0)

    @property
    def base_type(self) -> str:
        """``audio/webm;codecs=opus`` is recorded by browsers as ``audio/webm``."""
        return self.mime_type.split(";", 1)[0].strip().lower()

    @property
    def is_audio(self) -> bool:
        return self.base_type.startswith("audio/")


class ExtractionRequest(AIModel):
    """Exactly one of ``media`` or ``text``. Carries no user, site or org identity."""

    kind: ExtractionKind
    language: Language
    media: Media | None = None
    text: str | None = Field(default=None, min_length=1, max_length=MAX_TEXT_CHARS)

    @model_validator(mode="after")
    def _one_input(self) -> Self:
        if (self.media is None) == (self.text is None):
            raise ValueError("provide exactly one of media or text")
        return self

    @property
    def content_sha256(self) -> str:
        """Hash of the raw input alone; this is the replay fixture key."""
        raw = self.media.data if self.media else (self.text or "").encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    @property
    def request_sha256(self) -> str:
        """Hash of everything that shapes the answer; this is the cache key."""
        source = self.media.base_type if self.media else "text"
        prefix = f"{self.kind}\n{self.language}\n{source}\n{self.content_sha256}"
        return hashlib.sha256(prefix.encode("utf-8")).hexdigest()


class ExtractionResult(AIModel):
    candidate: TurnCandidate | DocumentCandidate | TwistPrimitiveBatch
    provider: str
    model_id: str
    prompt_version: str
    schema_version: str = SCHEMA_VERSION
    input_sha256: str
    latency_ms: int = Field(ge=0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    attempts: int = Field(ge=0)
    cached: bool = False


@runtime_checkable
class ExtractionPort(Protocol):
    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        """Return a schema-valid candidate or raise an ``AIError``."""
        ...


# -- Media checks shared by every provider ------------------------------------

_SIGNATURES: Final[dict[str, tuple[tuple[int, bytes], ...]]] = {
    "audio/wav": ((0, b"RIFF"),),
    "audio/x-wav": ((0, b"RIFF"),),
    "audio/webm": ((0, b"\x1a\x45\xdf\xa3"),),
    "audio/ogg": ((0, b"OggS"),),
    "audio/flac": ((0, b"fLaC"),),
    "audio/mp4": ((4, b"ftyp"),),
    "audio/m4a": ((4, b"ftyp"),),
    "audio/mpeg": ((0, b"ID3"), (0, b"\xff\xfb"), (0, b"\xff\xf3"), (0, b"\xff\xf2")),
    "audio/mp3": ((0, b"ID3"), (0, b"\xff\xfb"), (0, b"\xff\xf3"), (0, b"\xff\xf2")),
    "audio/aac": ((0, b"\xff\xf1"), (0, b"\xff\xf9")),
    "image/jpeg": ((0, b"\xff\xd8\xff"),),
    "image/png": ((0, b"\x89PNG\r\n\x1a\n"),),
    "image/webp": ((8, b"WEBP"),),
    "application/pdf": ((0, b"%PDF"),),
}


def check_media(request: ExtractionRequest) -> None:
    """Enforce 30 s / 2 MB on audio, a size cap on documents, and real file types."""
    media = request.media
    if media is None:
        if request.kind is ExtractionKind.DOCUMENT:
            raise MediaRejectedError("a document needs a photo or PDF")
        return
    signatures = _SIGNATURES.get(media.base_type)
    if signatures is None:
        raise MediaRejectedError(f"unsupported media type: {media.base_type}")
    if not any(media.data[at : at + len(magic)] == magic for at, magic in signatures):
        raise MediaRejectedError("the file content does not match its declared type")
    if media.is_audio == (request.kind is ExtractionKind.DOCUMENT):
        raise MediaRejectedError(f"{media.base_type} is not valid for {request.kind}")
    if not media.is_audio:
        if len(media.data) > MAX_DOCUMENT_BYTES:
            raise MediaRejectedError("the document is larger than 10 MB")
        return
    if len(media.data) > MAX_AUDIO_BYTES:
        raise MediaTooLongError("the recording is larger than 2 MB")
    seconds = audio_seconds(media)
    if seconds is None:
        raise MediaRejectedError("the recording length is unknown")
    if seconds > MAX_AUDIO_SECONDS:
        raise MediaTooLongError("the recording is longer than 30 seconds")


def audio_seconds(media: Media) -> float | None:
    """Measured for WAV; otherwise the length the client declared."""
    if media.base_type in {"audio/wav", "audio/x-wav"}:
        try:
            with wave.open(io.BytesIO(media.data)) as reader:
                return float(reader.getnframes() / reader.getframerate())
        except (wave.Error, EOFError, ZeroDivisionError) as error:
            raise MediaRejectedError("the WAV file is damaged") from error
    return media.duration_seconds
