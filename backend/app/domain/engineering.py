"""Expected concrete and cement against what was issued."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.domain.common import HUNDRED, ZERO, DomainError, Trace, q, trace
from app.domain.units import SQFT_M2

SCOPE_ORDER = ("TASK", "SITE", "PROJECT", "ORG")
BAG_KG = Decimal(50)  # only for showing a bag count beside kg; never used to convert an entry


@dataclass(frozen=True, slots=True)
class Spec:
    id: object
    scope_type: str
    scope_id: object
    grade: str
    version: int
    status: str
    cement_kg_per_m3: Decimal
    wastage_min_pct: Decimal = Decimal(5)
    wastage_max_pct: Decimal = Decimal(10)
    curing_days: int = 7


@dataclass(frozen=True, slots=True)
class Slab:
    area_sqft: Decimal
    thickness_mm: Decimal
    beam_allowance_pct: Decimal | None = None


@dataclass(frozen=True, slots=True)
class Expected:
    volume_m3: Decimal
    cement_kg: Decimal
    bags: Decimal
    band_low_kg: Decimal
    band_high_kg: Decimal
    formula_trace_json: Trace


@dataclass(frozen=True, slots=True)
class Variance:
    status: str  # ABOVE_EXPECTED | WITHIN_EXPECTED | BELOW_EXPECTED
    actual_kg: Decimal
    difference_kg: Decimal
    difference_pct: Decimal
    note: str
    formula_trace_json: Trace


def choose_spec(
    specs: Sequence[Spec], scopes: dict[str, object], pinned_id: object | None = None
) -> Spec:
    """The version pinned to the work wins. Otherwise the narrowest scope's latest approval."""
    approved = [s for s in specs if s.status == "APPROVED"]
    if pinned_id is not None:
        # A superseded version stays valid for work that was pinned to it.
        for spec in specs:
            if spec.id == pinned_id and spec.status in ("APPROVED", "SUPERSEDED"):
                return spec
        raise DomainError("SPEC_NOT_APPROVED", "The spec set for this work is not approved.")
    for scope in SCOPE_ORDER:
        matches = [s for s in approved if s.scope_type == scope and s.scope_id == scopes.get(scope)]
        if matches:
            return max(matches, key=lambda s: s.version)
    raise DomainError("NO_APPROVED_SPEC", "No approved spec covers this work yet.")


def expected_cement(slab: Slab, spec: Spec) -> Expected:
    if slab.area_sqft <= 0 or slab.thickness_mm <= 0:
        raise DomainError("INVALID_SLAB", "Area and thickness must be more than zero.")
    volume = slab.area_sqft * SQFT_M2 * slab.thickness_mm / 1000
    if slab.beam_allowance_pct is not None:
        volume *= 1 + slab.beam_allowance_pct / HUNDRED
    cement = volume * spec.cement_kg_per_m3
    low = cement * (1 + spec.wastage_min_pct / HUNDRED)
    high = cement * (1 + spec.wastage_max_pct / HUNDRED)
    return Expected(q(volume, 4), q(cement, 1), q(cement / BAG_KG), q(low, 1), q(high, 1), trace(
        "area_sqft * 0.092903 * thickness_mm / 1000 * cement_kg_per_m3",
        {
            "area_sqft": slab.area_sqft, "thickness_mm": slab.thickness_mm,
            "beam_allowance_pct": slab.beam_allowance_pct, "grade": spec.grade,
            "cement_kg_per_m3": spec.cement_kg_per_m3, "spec_id": spec.id,
            "spec_version": spec.version, "wastage_min_pct": spec.wastage_min_pct,
            "wastage_max_pct": spec.wastage_max_pct,
        },
        q(cement, 1), volume_m3=q(volume, 4), band_kg=[q(low, 1), q(high, 1)],
    ))


def combine(expected: Sequence[Expected]) -> Expected:
    """Sum rule: cement issued for several tasks together is compared with their total.

    Splitting one issue between tasks would invent a variance for each of them.
    """
    if not expected:
        raise DomainError("NO_WORK", "There is no measured work to compare with.")
    if len(expected) == 1:
        return expected[0]

    def total(name: str) -> Decimal:
        return sum((getattr(e, name) for e in expected), ZERO)

    return Expected(
        total("volume_m3"), total("cement_kg"), total("bags"), total("band_low_kg"),
        total("band_high_kg"), trace(
            "sum over tasks", {"tasks": [e.formula_trace_json for e in expected]},
            total("cement_kg"),
        ),
    )


def compare(expected: Expected, actual_kg: Decimal) -> Variance:
    low, high, base = expected.band_low_kg, expected.band_high_kg, expected.cement_kg
    if actual_kg > high:
        status, limit = "ABOVE_EXPECTED", high
        note = "More cement was issued than expected. Check measurements, returns and entries."
    elif actual_kg < base:
        status, limit = "BELOW_EXPECTED", base
        note = "Less cement was issued than the mix needs. Check for missing entries."
    else:
        status, limit = "WITHIN_EXPECTED", actual_kg
        note = "Cement use is within the expected range."
    difference = actual_kg - limit
    pct = difference / limit * HUNDRED if limit else ZERO
    return Variance(status, actual_kg, q(difference, 1), q(pct, 1), note, trace(
        "(actual - limit) / limit * 100", {"actual_kg": actual_kg, "limit_kg": limit},
        q(pct, 1), difference_kg=q(difference, 1), band_kg=[low, high],
    ))
