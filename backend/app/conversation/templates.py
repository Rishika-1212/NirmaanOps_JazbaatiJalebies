"""Fixed wording, loaded from ``phrases/*.json`` and checked at import.

Users hear only these sentences; the model never writes them. Outcome wording is
not available through ``render``: it has to go through ``render_outcome``, which
picks the sentence from the state, so "Ho gaya" cannot be produced for anything
except ``COMMITTED``.
"""

from __future__ import annotations

import json
import string
import unicodedata
from collections.abc import Mapping
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Final

from app.conversation.dtos import Language, StrictModel, UnitCode, canonical_decimal
from app.conversation.states import ConversationState

PHRASES_DIR: Final = Path(__file__).parent / "phrases"
MAX_SLOT_CHARS: Final = 80


class PhraseKey(StrEnum):
    OUTCOME_COMMITTED = "outcome.committed"
    OUTCOME_PENDING_SYNC = "outcome.pending_sync"
    OUTCOME_FAILED = "outcome.failed"
    OUTCOME_UNKNOWN = "outcome.unknown"
    OUTCOME_CANCELLED = "outcome.cancelled"
    OUTCOME_EXPIRED = "outcome.expired"
    NEXT_PROMPT = "next.prompt"

    CONFIRM_READBACK = "confirm.readback"
    CONFIRM_CORRECTED = "confirm.corrected"
    CONFIRM_UNCLEAR = "confirm.unclear"
    CONFIRM_WAIT_FOR_READBACK = "confirm.wait_for_readback"
    CONFIRM_SAY_CHANGE_AGAIN = "confirm.say_change_again"

    LINE_RECEIPT = "line.receipt"
    LINE_ISSUE = "line.issue"
    LINE_ATTENDANCE = "line.attendance"
    LINE_PROGRESS = "line.progress"
    LINE_COUNT = "line.count"
    LINE_DATED = "line.dated"
    LINE_NOT_INCLUDED = "line.not_included"
    AMOUNT = "amount"
    AMOUNT_WITH_PACK = "amount.with_pack"

    CLARIFY_ABOUT = "clarify.about"
    CLARIFY_MATERIAL = "clarify.material"
    CLARIFY_COUNT = "clarify.count"
    CLARIFY_UNIT = "clarify.unit"
    CLARIFY_PACK_SIZE = "clarify.pack_size"
    CLARIFY_VENDOR = "clarify.vendor"
    CLARIFY_DESTINATION = "clarify.destination"
    CLARIFY_TASK = "clarify.task"
    CLARIFY_DATE = "clarify.date"
    CLARIFY_NUMBER = "clarify.number"
    CLARIFY_PACK_OR_TOTAL = "clarify.pack_or_total"
    CLARIFY_BRASS = "clarify.brass"
    CLARIFY_KEYPAD = "clarify.keypad"
    CLARIFY_PM_DRAFT = "clarify.pm_draft"

    REFUSE_FINANCE = "refuse.finance"
    REFUSE_PERMISSION = "refuse.permission"
    REFUSE_RULES = "refuse.rules"
    ERROR_NOT_HEARD = "error.not_heard"
    ERROR_TOO_LONG = "error.too_long"


_OUTCOME_KEYS: Final[Mapping[ConversationState, PhraseKey]] = MappingProxyType(
    {
        ConversationState.COMMITTED: PhraseKey.OUTCOME_COMMITTED,
        ConversationState.PENDING_SYNC: PhraseKey.OUTCOME_PENDING_SYNC,
        ConversationState.FAILED: PhraseKey.OUTCOME_FAILED,
        ConversationState.EXECUTING: PhraseKey.OUTCOME_UNKNOWN,
        ConversationState.CANCELLED: PhraseKey.OUTCOME_CANCELLED,
        ConversationState.EXPIRED: PhraseKey.OUTCOME_EXPIRED,
    }
)
_PROTECTED: Final = frozenset(_OUTCOME_KEYS.values())


class RenderedPhrase(StrictModel):
    """``key`` lets the TTS layer look up a pre-recorded clip."""

    key: PhraseKey
    language: Language
    text: str


class OutcomeMessage(StrictModel):
    outcome: RenderedPhrase
    next_prompt: RenderedPhrase

    @property
    def text(self) -> str:
        return f"{self.outcome.text} {self.next_prompt.text}"


class PhraseBookError(RuntimeError):
    """The phrase files are incomplete or inconsistent."""


def _placeholders(template: str) -> frozenset[str]:
    names = set()
    for _, name, spec, conversion in string.Formatter().parse(template):
        if name is None:
            continue
        if not name.isidentifier() or spec or conversion:
            raise PhraseBookError(f"only plain {{name}} placeholders are allowed: {template!r}")
        names.add(name)
    return frozenset(names)


class PhraseBook:
    def __init__(
        self,
        phrases: Mapping[Language, Mapping[str, str]],
        units: Mapping[Language, Mapping[str, str]],
    ) -> None:
        self._phrases = phrases
        self._units = units
        self._slots: dict[PhraseKey, frozenset[str]] = {}
        self._verify()

    @classmethod
    def load(cls, directory: Path = PHRASES_DIR) -> PhraseBook:
        phrases: dict[Language, Mapping[str, str]] = {}
        units: dict[Language, Mapping[str, str]] = {}
        for language in Language:
            data = json.loads((directory / f"{language.value}.json").read_text(encoding="utf-8"))
            if set(data) != {"phrases", "units"}:
                raise PhraseBookError(f"{language}: expected exactly 'phrases' and 'units'")
            phrases[language] = data["phrases"]
            units[language] = data["units"]
        return cls(phrases, units)

    def _verify(self) -> None:
        for language in Language:
            if set(self._phrases[language]) != {key.value for key in PhraseKey}:
                difference = set(self._phrases[language]) ^ {key.value for key in PhraseKey}
                raise PhraseBookError(f"{language}: phrase keys differ: {sorted(difference)}")
            if set(self._units[language]) != {unit.value for unit in UnitCode}:
                raise PhraseBookError(f"{language}: every unit needs a label")
            success = self._phrases[language][PhraseKey.OUTCOME_COMMITTED].strip(" .।!").casefold()
            for key in PhraseKey:
                template = self._phrases[language][key]
                if self._slots.setdefault(key, _placeholders(template)) != _placeholders(template):
                    raise PhraseBookError(f"{language}: placeholders differ for {key}")
                if key is not PhraseKey.OUTCOME_COMMITTED and success in template.casefold():
                    raise PhraseBookError(f"{language}: {key} contains the success wording")

    def _fill(self, key: PhraseKey, language: Language, slots: Mapping[str, str]) -> RenderedPhrase:
        expected = self._slots[key]
        if set(slots) != expected:
            raise ValueError(f"{key} needs {sorted(expected)}, received {sorted(slots)}")
        text = self._phrases[language][key].format_map(slots)
        return RenderedPhrase(key=key, language=language, text=text)

    def render(
        self, key: PhraseKey, language: Language, **slots: str | int | Decimal
    ) -> RenderedPhrase:
        """Render any phrase except an outcome."""
        if key in _PROTECTED:
            raise ValueError(f"{key} is chosen by state; use render_outcome")
        limit = None if key in _COMPOSED else MAX_SLOT_CHARS
        return self._fill(key, language, {n: _clean(v, limit) for n, v in slots.items()})

    def render_outcome(self, state: ConversationState, language: Language) -> OutcomeMessage:
        """Outcome sentence plus the "what next" prompt.

        Call with ``EXECUTING`` only once the reply is overdue: it means the
        outcome is not known yet.
        """
        key = _OUTCOME_KEYS.get(state)
        if key is None:
            raise ValueError(f"{state} is not an outcome")
        return OutcomeMessage(
            outcome=self._fill(key, language, {}),
            next_prompt=self._fill(PhraseKey.NEXT_PROMPT, language, {}),
        )

    def render_amount(
        self,
        language: Language,
        *,
        value: Decimal,
        unit: UnitCode,
        pack_size: Decimal | None = None,
        pack_unit: UnitCode | None = None,
    ) -> str:
        """Such as "40 bori (50 kilo wali)". A known pack is always read back."""
        if (pack_size is None) != (pack_unit is None):
            raise ValueError("pack_size and pack_unit go together")
        label = self._units[language][unit]
        if pack_size is None or pack_unit is None:
            return self.render(PhraseKey.AMOUNT, language, value=value, unit=label).text
        return self.render(
            PhraseKey.AMOUNT_WITH_PACK,
            language,
            value=value,
            unit=label,
            pack_size=pack_size,
            pack_unit=self._units[language][pack_unit],
        ).text

    def render_readback(
        self, language: Language, lines: tuple[str, ...], *, corrected: bool = False
    ) -> RenderedPhrase:
        """One read-back covering every part of the command, however many."""
        if not lines:
            raise ValueError("a read-back needs at least one line")
        key = PhraseKey.CONFIRM_CORRECTED if corrected else PhraseKey.CONFIRM_READBACK
        return self.render(key, language, summary="; ".join(lines))


# Built from other lines or the speaker's own words, so length is not capped.
_COMPOSED: Final = frozenset(
    {
        PhraseKey.CONFIRM_READBACK,
        PhraseKey.CONFIRM_CORRECTED,
        PhraseKey.LINE_ATTENDANCE,
        PhraseKey.LINE_DATED,
        PhraseKey.LINE_NOT_INCLUDED,
        PhraseKey.CLARIFY_ABOUT,
    }
)


def _clean(value: str | int | Decimal, limit: int | None) -> str:
    """Make a slot safe to speak and show.

    Names can originate in a photographed bill, so control and bidi characters
    are removed. Over-long values are refused rather than truncated: a shortened
    name or number could be confirmed as something it is not.
    """
    if isinstance(value, bool):
        raise TypeError("a boolean is not a phrase value")
    if isinstance(value, Decimal | int):
        return canonical_decimal(Decimal(value))
    kept = "".join(
        ch
        if unicodedata.category(ch) not in {"Cc", "Cf", "Zl", "Zp"} or ch in "\u200c\u200d"
        else " "
        for ch in value
    )
    text = " ".join(kept.split())
    if not text:
        raise ValueError("a phrase value cannot be blank")
    if limit is not None and len(text) > limit:
        raise ValueError(f"a phrase value cannot exceed {limit} characters")
    return text


PHRASE_BOOK: Final = PhraseBook.load()
