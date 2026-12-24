"""Concrete curing dates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from app.domain.common import DomainError, Trace, trace

COMPLETE_TEXT = "Curing complete. Formwork removal needs the engineer's approval."


@dataclass(frozen=True, slots=True)
class Curing:
    cure_until: date
    complete: bool
    days_left: int
    message: str
    formula_trace_json: Trace


def curing(
    pour_date: date, curing_days: int, today: date, approved_extension_days: int = 0,
    rain_days: int = 0,
) -> Curing:
    """Rain is recorded in the trace but never shortens curing."""
    if curing_days < 1 or approved_extension_days < 0:
        raise DomainError("INVALID_CURING", "Curing days are not valid.")
    until = pour_date + timedelta(days=curing_days + approved_extension_days)
    left = max((until - today).days, 0)
    message = COMPLETE_TEXT if left == 0 else (
        f"Keep curing until {until.isoformat()}. {left} day{'' if left == 1 else 's'} left."
    )
    return Curing(until, left == 0, left, message, trace(
        "pour_date + curing_days + approved_extension_days",
        {"pour_date": pour_date, "curing_days": curing_days,
         "approved_extension_days": approved_extension_days, "rain_days_ignored": rain_days}, until,
    ))
