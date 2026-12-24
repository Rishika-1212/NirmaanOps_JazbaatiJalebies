"""Wages, attendance checks, fatigue and productivity."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.domain.common import HUNDRED, ZERO, DomainError, Trace, q, trace

STANDARD_HOURS = Decimal(8)
DEFAULT_OT_MULTIPLIER = Decimal("2.0")
MAX_CONSECUTIVE_DAYS = 6
MAX_HOURS = Decimal(12)
PRODUCTIVITY_LIMIT_PCT = Decimal(35)
MIN_GANG = 3


@dataclass(frozen=True, slots=True)
class Wage:
    labour_cost: Decimal
    advance_recovery: Decimal
    net_payable: Decimal
    formula_trace_json: Trace


def wage(
    days: Decimal, daily_rate: Decimal, ot_hours: Decimal = ZERO,
    ot_multiplier: Decimal = DEFAULT_OT_MULTIPLIER, advance_recovery: Decimal = ZERO,
) -> Wage:
    """``labour_cost`` is what the work cost. ``net_payable`` is what is handed over.

    Recovering an advance changes the second, never the first.
    """
    if not Decimal(1) <= ot_multiplier <= Decimal(2):
        raise DomainError("INVALID_OT_MULTIPLIER", "Overtime multiplier must be from 1.0 to 2.0.")
    if min(days, daily_rate, ot_hours, advance_recovery) < 0:
        raise DomainError("INVALID_WAGE_INPUT", "Wage inputs cannot be negative.")
    cost = q(days * daily_rate + ot_hours * daily_rate / STANDARD_HOURS * ot_multiplier)
    if advance_recovery > cost:
        raise DomainError("RECOVERY_TOO_HIGH", "Advance recovery is more than the wage.",
                          labour_cost=cost, advance_recovery=advance_recovery)
    net = cost - advance_recovery
    return Wage(cost, advance_recovery, net, trace(
        "days * rate + ot_hours * rate / 8 * ot_multiplier; net = labour_cost - advance_recovery",
        {"days": days, "rate": daily_rate, "ot_hours": ot_hours, "ot_multiplier": ot_multiplier,
         "advance_recovery": advance_recovery},
        {"labour_cost": cost, "net_payable": net},
    ))


def check_skill_counts(total: int, by_skill: Mapping[str, int]) -> None:
    if any(n < 0 for n in by_skill.values()) or sum(by_skill.values()) != total:
        raise DomainError(
            "SKILL_COUNT_MISMATCH", "The count for each skill must add up to the total.",
            total=total, skill_total=sum(by_skill.values()),
        )


@dataclass(frozen=True, slots=True)
class Fatigue:
    consecutive_days: int
    hours: Decimal
    reasons: tuple[str, ...]


def fatigue(worked: Collection[date], on: date, hours: Decimal) -> Fatigue:
    """``worked`` holds the days worked, including ``on``."""
    days, run, cursor = set(worked), 0, on
    while cursor in days:
        run += 1
        cursor -= timedelta(days=1)
    reasons = []
    if run > MAX_CONSECUTIVE_DAYS:
        reasons.append("MORE_THAN_6_DAYS_IN_A_ROW")
    if hours > MAX_HOURS:
        reasons.append("MORE_THAN_12_HOURS")
    return Fatigue(run, hours, tuple(reasons))


@dataclass(frozen=True, slots=True)
class Productivity:
    hours_per_unit: Decimal
    above_baseline_pct: Decimal
    flagged: bool
    formula_trace_json: Trace


def productivity(
    person_hours: Decimal, output_qty: Decimal, baseline_hours_per_unit: Decimal, gang_size: int
) -> Productivity | None:
    """Compare a task with its norm. Judged for the task, never for one person: small gangs are
    not flagged, because that would single somebody out."""
    if output_qty <= 0 or baseline_hours_per_unit <= 0:
        return None
    actual = person_hours / output_qty
    above = (actual - baseline_hours_per_unit) / baseline_hours_per_unit * HUNDRED
    flagged = above > PRODUCTIVITY_LIMIT_PCT and gang_size >= MIN_GANG
    return Productivity(q(actual, 3), q(above, 1), flagged, trace(
        "(person_hours / output - baseline) / baseline * 100",
        {"person_hours": person_hours, "output": output_qty, "baseline": baseline_hours_per_unit,
         "gang_size": gang_size, "gang_floor": MIN_GANG},
        q(above, 1),
    ))
