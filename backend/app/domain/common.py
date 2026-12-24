"""Shared building blocks for the domain: exact decimals, traces and expected failures."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ZERO = Decimal(0)
HUNDRED = Decimal(100)
Trace = dict[str, Any]


class DomainError(Exception):
    """A rule was broken. ``code`` is stable; ``message`` is safe to show to a user."""

    def __init__(self, code: str, message: str, **facts: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.facts = {k: plain(v) for k, v in facts.items()}


class ClarificationNeeded(DomainError):
    """The input is ambiguous and must be asked about, never guessed."""


def dec(value: Decimal | int | str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError("money and quantities must be Decimal, int or str, never float")
    result = Decimal(value)
    if not result.is_finite():
        raise DomainError("INVALID_NUMBER", "The number is not valid.")
    return result


def q(value: Decimal, places: int = 2) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def plain(value: Any) -> Any:
    """JSON-ready copy with decimals as strings."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [plain(v) for v in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        raise TypeError("floats must not reach a trace")
    return str(value)


def trace(formula: str, inputs: Mapping[str, Any], result: Any, **extra: Any) -> Trace:
    """The ``formula_trace_json`` stored beside every calculated number."""
    return {"formula": formula, "inputs": plain(inputs), "result": plain(result), **plain(extra)}


def median(values: Iterable[Decimal]) -> Decimal:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("median of nothing")
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


@dataclass(frozen=True, slots=True)
class Amount:
    """A calculated number together with how it was reached."""

    value: Decimal
    formula_trace_json: Trace


_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_valid(gstin: str) -> bool:
    """Validate Indian 15-character GSTIN format and mod-36 check digit."""
    code = gstin.strip().upper()
    if len(code) != 15 or code[13] != "Z":
        return False
    if not code[:2].isdigit() or not code[2:7].isalpha() or not code[7:11].isdigit() or not code[11].isalpha():
        return False
    if any(ch not in _GSTIN_CHARS for ch in code):
        return False
    total = 0
    for idx, ch in enumerate(code[:14]):
        product = _GSTIN_CHARS.index(ch) * (2 if idx % 2 else 1)
        quotient, remainder = divmod(product, 36)
        total += quotient + remainder
    check = (36 - (total % 36)) % 36
    return code[14] == _GSTIN_CHARS[check]
