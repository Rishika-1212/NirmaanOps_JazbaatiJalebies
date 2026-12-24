"""Versioned prompts. Changing wording means adding a new file and version."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

from app.infrastructure.ai.ports import ExtractionKind

_VERSIONS = {
    ExtractionKind.TURN: ("turn/1", "turn_v1.md"),
    ExtractionKind.DOCUMENT: ("document/1", "document_v1.md"),
    ExtractionKind.TWIST: ("twist/1", "twist_v1.md"),
}


@dataclass(frozen=True, slots=True)
class Prompt:
    version: str
    text: str


@cache
def load_prompt(kind: ExtractionKind) -> Prompt:
    version, filename = _VERSIONS[kind]
    return Prompt(version, (Path(__file__).parent / filename).read_text(encoding="utf-8").strip())
