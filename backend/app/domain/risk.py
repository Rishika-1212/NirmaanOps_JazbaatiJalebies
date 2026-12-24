"""Grouping review signals into cases, and the rule that nobody is ever accused."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.domain.common import DomainError

FORBIDDEN = (
    "fraud detected", "theft", "stolen", "payment frozen", "fake location", "proven wastage",
)
_FORBIDDEN = re.compile(
    "|".join(rf"\b{re.escape(p).replace(chr(92) + ' ', chr(92) + 's+')}\b" for p in FORBIDDEN),
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Signal:
    type: str
    severity: str  # HIGH | REVIEW | INFO
    correlation_key: str


def guard_wording(text: str) -> str:
    """Return ``text`` unchanged, or refuse it if it states an accusation as fact."""
    match = _FORBIDDEN.search(text)
    if match:
        raise DomainError("FORBIDDEN_WORDING", "This wording is not allowed.", phrase=match[0])
    return text


def correlation_key(
    site_id: object | None = None, *, bill_id: object | None = None,
    material_id: object | None = None, task_id: object | None = None,
    worker_id: object | None = None,
) -> str:
    """Signals about one bill, or one task, material or worker at a site, belong together."""
    if bill_id is not None:
        return f"bill:{bill_id}"
    for name, value in (("task", task_id), ("material", material_id), ("worker", worker_id)):
        if value is not None:
            return f"site:{site_id}:{name}:{value}"
    return f"site:{site_id}"


def priority(signals: Sequence[Signal]) -> str:
    if any(s.severity == "HIGH" for s in signals) or len({s.type for s in signals}) >= 2:
        return "HIGH"
    return "MEDIUM" if any(s.severity == "REVIEW" for s in signals) else "LOW"
