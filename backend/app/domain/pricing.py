"""Price baselines, price review and duplicate-bill rules. All rates exclude GST."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.domain.common import HUNDRED, ZERO, DomainError, Trace, median, q, trace

WINDOW_DAYS = 30
MIN_POINTS = 5
REVIEW_PCT = Decimal(5)
MAD_SCALE = Decimal("1.4826")
MAD_CUTOFF = Decimal("3.5")
ISOLATION_FOREST_MIN = 30
NOT_ENOUGH = "not enough history"


@dataclass(frozen=True, slots=True)
class PricePoint:
    """One past purchase in the comparable bucket (same material, grade and unit)."""

    vendor_id: object
    rate_ex_gst: Decimal
    on: date


@dataclass(frozen=True, slots=True)
class Baseline:
    rate: Decimal | None
    source: str  # contracted | vendor_30d_median | all_vendor_30d_median | not enough history
    n: int
    formula_trace_json: Trace


@dataclass(frozen=True, slots=True)
class PriceCheck:
    severity: str | None  # REVIEW | INFO | None
    deviation_pct: Decimal | None
    baseline: Baseline
    formula_trace_json: Trace


def ex_gst(rate: Decimal, gst_pct: Decimal, *, inclusive: bool) -> Decimal:
    return rate / (1 + gst_pct / HUNDRED) if inclusive else rate


def _recent(points: Sequence[PricePoint], as_of: date) -> list[PricePoint]:
    start = as_of - timedelta(days=WINDOW_DAYS)
    return [p for p in points if start <= p.on <= as_of]


def baseline(
    points: Sequence[PricePoint], vendor_id: object, as_of: date,
    contracted_rate: Decimal | None = None,
) -> Baseline:
    recent = _recent(points, as_of)
    own = [p.rate_ex_gst for p in recent if p.vendor_id == vendor_id]
    everyone = [p.rate_ex_gst for p in recent]
    counts = {"vendor_points": len(own), "all_points": len(everyone), "minimum": MIN_POINTS}
    if contracted_rate is not None:
        rate, source, n = contracted_rate, "contracted", 1
    elif len(own) >= MIN_POINTS:
        rate, source, n = median(own), "vendor_30d_median", len(own)
    elif len(everyone) >= MIN_POINTS:
        rate, source, n = median(everyone), "all_vendor_30d_median", len(everyone)
    else:
        return Baseline(None, NOT_ENOUGH, len(everyone), trace("none", counts, None))
    return Baseline(rate, source, n, trace(source, counts, rate, window_days=WINDOW_DAYS))


def check_price(
    rate: Decimal, points: Sequence[PricePoint], vendor_id: object, as_of: date,
    contracted_rate: Decimal | None = None,
) -> PriceCheck:
    """Tier 1. More than 5% above the baseline is REVIEW. A statistical outlier alone is INFO."""
    base = baseline(points, vendor_id, as_of, contracted_rate)
    deviation = None
    severity = None
    if base.rate:
        deviation = (rate - base.rate) / base.rate * HUNDRED
        if deviation > REVIEW_PCT:
            severity = "REVIEW"
    score = None
    rates = [p.rate_ex_gst for p in _recent(points, as_of)]
    if severity is None and len(rates) >= MIN_POINTS:
        mid = median(rates)
        mad = median(abs(r - mid) for r in rates)
        if mad != ZERO:
            score = abs(rate - mid) / (MAD_SCALE * mad)
            if score > MAD_CUTOFF:
                severity = "INFO"
    return PriceCheck(severity, q(deviation, 1) if deviation is not None else None, base, trace(
        "(rate - baseline) / baseline * 100",
        {"rate": rate, "baseline": base.rate, "review_above_pct": REVIEW_PCT},
        deviation, source=base.source, n=base.n, mad_score=score,
    ))


def isolation_forest_allowed(n: int) -> bool:
    """Tier 2 is advisory only and needs real history."""
    return n >= ISOLATION_FOREST_MIN


@dataclass(frozen=True, slots=True)
class BillFacts:
    id: object
    vendor_id: object
    site_id: object
    invoice_no: str
    invoice_date: date
    total: Decimal
    entered_at: datetime
    file_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class DuplicateFinding:
    kind: str  # SAME_FILE | SAME_INVOICE | SIMILAR_BILL | SPLIT_BILL
    severity: str
    other_ids: tuple[object, ...]
    formula_trace_json: Trace


def normalise_invoice_no(value: str) -> str:
    """"INV-001/24" and "inv 1 24" match. Number groups stay apart, so 1/24 is not 12/4."""
    parts = re.findall(r"[A-Z]+|[0-9]+", value.upper())
    return "-".join(p.lstrip("0") or "0" if p.isdigit() else p for p in parts)


def find_duplicates(
    bill: BillFacts, others: Sequence[BillFacts], approval_threshold: Decimal
) -> list[DuplicateFinding]:
    found: list[DuplicateFinding] = []
    flagged: set[object] = set()

    def add(kind: str, severity: str, hits: list[BillFacts], formula: str, **inputs: object):
        if hits:
            flagged.update(h.id for h in hits)
            found.append(DuplicateFinding(
                kind, severity, tuple(h.id for h in hits), trace(formula, inputs, len(hits))
            ))

    others = [o for o in others if o.id != bill.id]
    add("SAME_FILE", "HIGH", [
        o for o in others if bill.file_sha256 and o.file_sha256 == bill.file_sha256
    ], "sha256 equal")
    same_vendor = [o for o in others if o.vendor_id == bill.vendor_id]
    number = normalise_invoice_no(bill.invoice_no)
    add("SAME_INVOICE", "HIGH", [
        o for o in same_vendor
        if o.id not in flagged and normalise_invoice_no(o.invoice_no) == number
    ], "same vendor and invoice number", invoice_no=number)
    add("SIMILAR_BILL", "REVIEW", [
        o for o in same_vendor
        if o.id not in flagged
        and abs(o.total - bill.total) * HUNDRED <= max(o.total, bill.total)
        and abs((o.invoice_date - bill.invoice_date).days) <= 3
    ], "amount within 1% and date within 3 days", total=bill.total)
    near = [
        o for o in same_vendor
        if o.id not in flagged and o.site_id == bill.site_id
        and abs(o.entered_at - bill.entered_at) <= timedelta(hours=24)
        and o.total < approval_threshold
    ]
    combined = bill.total + sum((o.total for o in near), ZERO)
    if bill.total < approval_threshold <= combined:
        add("SPLIT_BILL", "REVIEW", near, "bills within 24h, each below the limit, together above",
            combined=combined, limit=approval_threshold)
    return found


@dataclass(frozen=True, slots=True)
class GstSplit:
    cgst: Decimal
    sgst: Decimal
    igst: Decimal


def split_gst(tax: Decimal, supplier_state: str, buyer_state: str) -> GstSplit:
    """Same state: CGST + SGST that add back exactly. Different state: IGST."""
    if tax < 0:
        raise DomainError("INVALID_TAX", "Tax cannot be negative.")
    if supplier_state != buyer_state:
        return GstSplit(ZERO, ZERO, tax)
    half = q(tax / 2)
    return GstSplit(half, tax - half, ZERO)
