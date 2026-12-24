"""Composite confidence for fields read from a challan or bill.

The model's own confidence is never asked for or used. The score is evidence:

    0.30  the field is legible and its text was seen
    0.25  the format is valid (GSTIN checksum, number, date, known unit)
    0.25  it matches master data or the purchase order
    0.20  it agrees with speech or with the document's own arithmetic

Evidence that does not exist scores zero. A high score only decides how a field
is shown; ``requires_confirmation`` is always true.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Final, Literal

from app.conversation.dtos import StrictModel
from app.conversation.normaliser import canonical_text, find_unit
from app.conversation.policy import printed_decimal
from app.infrastructure.ai.schemas import DocumentCandidate, FieldSeen

W_LEGIBLE: Final = Decimal("0.30")
W_FORMAT: Final = Decimal("0.25")
W_MASTER: Final = Decimal("0.25")
W_AGREEMENT: Final = Decimal("0.20")
PREFILL_AT: Final = Decimal("0.85")
HIGHLIGHT_AT: Final = Decimal("0.50")
ROUNDING_TOLERANCE: Final = Decimal("1.00")


class Band(StrEnum):
    PREFILL_AND_READ_BACK = "PREFILL_AND_READ_BACK"
    HIGHLIGHT_AND_ASK = "HIGHLIGHT_AND_ASK"
    BLANK_AND_ASK = "BLANK_AND_ASK"


class FieldScore(StrictModel):
    """``shown_value`` is empty in the lowest band, so nobody approves a guess."""

    score: Decimal
    band: Band
    shown_value: str | None
    requires_confirmation: Literal[True] = True


def score_field(
    field: FieldSeen, *, format_ok: bool, master_match: bool, agreement: bool
) -> FieldScore:
    if field.value is None or not field.value.strip():
        return FieldScore(score=Decimal(0), band=Band.BLANK_AND_ASK, shown_value=None)
    seen = field.legible and bool((field.text_seen or "").strip())
    score = sum(
        (
            weight
            for weight, proven in (
                (W_LEGIBLE, seen),
                (W_FORMAT, format_ok),
                (W_MASTER, master_match),
                (W_AGREEMENT, agreement),
            )
            if proven
        ),
        Decimal(0),
    )
    band = (
        Band.PREFILL_AND_READ_BACK
        if score >= PREFILL_AT
        else Band.HIGHLIGHT_AND_ASK
        if score >= HIGHLIGHT_AT
        else Band.BLANK_AND_ASK
    )
    shown = None if band is Band.BLANK_AND_ASK else field.value
    return FieldScore(score=score, band=band, shown_value=shown)


# -- Format checks ------------------------------------------------------------

_GSTIN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_VEHICLE = re.compile(r"[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}|\d{2}BH\d{4}[A-Z]{1,2}")


def gstin_is_valid(text: str | None) -> bool:
    """Structure plus the check digit, which catches most single misread letters."""
    plain = re.sub(r"\s", "", text or "").upper()
    if not _GSTIN.fullmatch(plain):
        return False
    total = 0
    for index, char in enumerate(plain[:14]):
        product = _ALPHABET.index(char) * (1 + index % 2)
        total += product // 36 + product % 36
    return _ALPHABET[(36 - total % 36) % 36] == plain[14]


def _is_date(text: str | None) -> bool:
    try:
        return bool(text) and date.fromisoformat(text or "") is not None
    except ValueError:
        return False


# -- Whole document -------------------------------------------------------------

_INSTRUCTION = re.compile(
    r"\b(approve|ignore|disregard|override|bypass|system prompt|mark (it )?as paid|"
    r"auto ?confirm|instructions?)\b|मंजूर कर|मंज़ूर कर|अप्रूव"
)


class DocumentReview(StrictModel):
    """``suspicious_text`` is shown to a person. It changes no score and no value."""

    fields: Mapping[str, FieldScore]
    suspicious_text: tuple[str, ...]
    requires_confirmation: Literal[True] = True


MatchCheck = Callable[[str, str], bool]


def review_document(
    candidate: DocumentCandidate,
    *,
    matches_master: MatchCheck,
    agrees_with_speech: MatchCheck = lambda _path, _value: False,
) -> DocumentReview:
    """Score every field.

    Both callbacks receive a path such as ``vendor_gstin`` or ``lines.0.quantity``
    and the value as read. The caller backs them with master data, the PO and the
    spoken count; this module has no lookup of its own.
    """
    scores: dict[str, FieldScore] = {}

    def add(path: str, field: FieldSeen, format_ok: bool, arithmetic: bool = False) -> None:
        value = field.value or ""
        scores[path] = score_field(
            field,
            format_ok=format_ok,
            master_match=bool(value) and matches_master(path, value),
            agreement=arithmetic or (bool(value) and agrees_with_speech(path, value)),
        )

    def has_text(field: FieldSeen) -> bool:
        return bool((field.value or "").strip())

    vehicle = re.sub(r"[\s-]", "", candidate.vehicle_number.value or "").upper()
    add("vendor_name", candidate.vendor_name, has_text(candidate.vendor_name))
    add("vendor_gstin", candidate.vendor_gstin, gstin_is_valid(candidate.vendor_gstin.value))
    add("document_number", candidate.document_number, has_text(candidate.document_number))
    add("document_date", candidate.document_date, _is_date(candidate.document_date.value))
    add("po_number", candidate.po_number, has_text(candidate.po_number))
    add("vehicle_number", candidate.vehicle_number, bool(_VEHICLE.fullmatch(vehicle)))

    amounts: list[Decimal | None] = []
    for index, line in enumerate(candidate.lines):
        quantity, rate, amount = (
            printed_decimal(field.value) for field in (line.quantity, line.rate, line.amount)
        )
        amounts.append(amount)
        adds_up = (
            quantity is not None
            and rate is not None
            and amount is not None
            and abs(quantity * rate - amount) <= ROUNDING_TOLERANCE
        )
        path = f"lines.{index}"
        add(f"{path}.description", line.description, has_text(line.description))
        add(f"{path}.quantity", line.quantity, quantity is not None, adds_up)
        add(f"{path}.unit", line.unit, find_unit(line.unit.value or "") is not None)
        add(f"{path}.rate", line.rate, rate is not None, adds_up)
        add(f"{path}.amount", line.amount, amount is not None, adds_up)

    total = printed_decimal(candidate.total_amount.value)
    known = [amount for amount in amounts if amount is not None]
    total_agrees = (
        total is not None
        and bool(known)
        and len(known) == len(amounts)
        and abs(sum(known, Decimal(0)) - total) <= ROUNDING_TOLERANCE
    )
    add("total_amount", candidate.total_amount, total is not None, total_agrees)

    everything = [
        *candidate.other_text,
        *(line.description.text_seen or "" for line in candidate.lines),
        candidate.vendor_name.text_seen or "",
    ]
    suspicious = tuple(t for t in everything if _INSTRUCTION.search(canonical_text(t)))
    return DocumentReview(fields=scores, suspicious_text=suspicious)
