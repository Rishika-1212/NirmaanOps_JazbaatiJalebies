"""Vendor delivery reliability and what a unit really costs."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.domain.common import HUNDRED, ZERO, DomainError, Trace, q, trace

MIN_DROPS = 5
NOT_ENOUGH = "not enough history"


@dataclass(frozen=True, slots=True)
class Drop:
    ordered: Decimal
    accepted: Decimal
    promised_on: date
    delivered_on: date


@dataclass(frozen=True, slots=True)
class Reliability:
    status: str  # ok | not enough history
    drops: int
    on_time_pct: Decimal | None
    fill_pct: Decimal | None
    formula_trace_json: Trace


def reliability(drops: Sequence[Drop]) -> Reliability:
    n = len(drops)
    if n < MIN_DROPS:
        return Reliability(NOT_ENOUGH, n, None, None, trace(
            "none", {"drops": n, "minimum": MIN_DROPS}, None
        ))
    on_time = q(Decimal(sum(d.delivered_on <= d.promised_on for d in drops)) / n * HUNDRED, 1)
    ordered = sum((d.ordered for d in drops), ZERO)
    fill = q(sum((min(d.accepted, d.ordered) for d in drops), ZERO) / ordered * HUNDRED, 1)
    return Reliability("ok", n, on_time, fill, trace(
        "on time = drops on or before promise / drops; fill = accepted / ordered", {"drops": n},
        {"on_time_pct": on_time, "fill_pct": fill},
    ))


def landed_rate(
    rate: Decimal, billed_qty: Decimal, accepted_qty: Decimal, freight: Decimal = ZERO,
    unloading: Decimal = ZERO,
) -> tuple[Decimal, Trace]:
    """Everything paid, divided by what was usable."""
    if accepted_qty <= 0:
        raise DomainError("NOTHING_ACCEPTED", "Nothing was accepted, so there is no landed rate.")
    value = q((rate * billed_qty + freight + unloading) / accepted_qty)
    return value, trace(
        "(rate * billed_qty + freight + unloading) / accepted_qty",
        {"rate": rate, "billed_qty": billed_qty, "accepted_qty": accepted_qty, "freight": freight,
         "unloading": unloading}, value,
    )
