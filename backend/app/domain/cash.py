"""Pay dates, RA bill tax split, cash runway and which payment matters most."""

from __future__ import annotations

import calendar
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.domain.common import HUNDRED, ZERO, DomainError, Trace, q, trace

COUNTED_FUNDING = ("VERIFIED", "RECEIVED")


def _month_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def next_payroll_date(cycle: str, day: int, after: date, anchor: date | None = None) -> date:
    """First pay date on or after ``after``.

    ``day`` is an ISO weekday (1 = Monday) for WEEKLY and FORTNIGHTLY, or a day of the month for
    MONTHLY. A 31st falls back to the month's last day. ``anchor`` is any past fortnightly pay
    date; without it, fortnights are counted from a fixed week.
    """
    if cycle == "MONTHLY":
        this = _month_day(after.year, after.month, day)
        if this >= after:
            return this
        year, month = (after.year + 1, 1) if after.month == 12 else (after.year, after.month + 1)
        return _month_day(year, month, day)
    if cycle not in ("WEEKLY", "FORTNIGHTLY") or not 1 <= day <= 7:
        raise DomainError("INVALID_PAYROLL_CYCLE", "The payroll cycle or day is not valid.")
    found = after + timedelta(days=(day - after.isoweekday()) % 7)
    if cycle == "FORTNIGHTLY":
        base = anchor or date(2024, 1, 1) + timedelta(days=day - 1)
        if ((found - base).days // 7) % 2:
            found += timedelta(days=7)
    return found


def payroll_dates(
    cycle: str, day: int, start: date, end: date, anchor: date | None = None
) -> list[date]:
    dates, cursor = [], start
    while (found := next_payroll_date(cycle, day, cursor, anchor)) <= end:
        dates.append(found)
        cursor = found + timedelta(days=1)
    return dates


@dataclass(frozen=True, slots=True)
class RaBill:
    net_ra: Decimal
    output_gst_payable: Decimal
    gst_due_on: date
    cash_in: Decimal
    formula_trace_json: Trace


def split_ra_bill(
    gross_ex_gst: Decimal, gst_pct: Decimal, invoice_date: date, *,
    retention_pct: Decimal = ZERO, tds_pct: Decimal = ZERO, advance_recovery: Decimal = ZERO,
) -> RaBill:
    """``net_ra`` is ours to spend. The GST collected is owed to the government, so it is a
    separate obligation (due on the 20th of the next month) and never counted as income."""
    retention = q(gross_ex_gst * retention_pct / HUNDRED)
    tds = q(gross_ex_gst * tds_pct / HUNDRED)
    net = q(gross_ex_gst) - retention - tds - advance_recovery
    if net < 0:
        raise DomainError("RA_NEGATIVE", "Deductions are more than the bill.")
    gst = q(gross_ex_gst * gst_pct / HUNDRED)
    year, month = (
        (invoice_date.year + 1, 1) if invoice_date.month == 12
        else (invoice_date.year, invoice_date.month + 1)
    )
    return RaBill(net, gst, date(year, month, 20), net + gst, trace(
        "gross - retention - tds - advance_recovery; gst kept separate",
        {"gross": gross_ex_gst, "retention": retention, "tds": tds,
         "advance_recovery": advance_recovery, "gst_pct": gst_pct},
        {"net_ra": net, "output_gst_payable": gst},
    ))


@dataclass(frozen=True, slots=True)
class Funding:
    id: object
    amount: Decimal
    status: str  # EXPECTED | VERIFIED | RECEIVED
    on: date


@dataclass(frozen=True, slots=True)
class Outflow:
    id: object
    label: str
    amount: Decimal
    due_on: date


@dataclass(frozen=True, slots=True)
class Runway:
    opening: Decimal
    first_shortfall_on: date | None
    lowest_balance: Decimal
    shortfall: Decimal
    expected_not_counted: Decimal
    shortfall_if_expected_arrives: Decimal
    days: tuple[dict[str, object], ...]
    formula_trace_json: Trace


def runway(
    opening: Decimal, funding: Sequence[Funding], outflows: Sequence[Outflow],
    start: date, days: int = 30,
) -> Runway:
    """Day-by-day cash. Only VERIFIED or RECEIVED money counts; EXPECTED money is shown apart.

    ``opening`` already includes money received before ``start``. Overdue payments fall on day 1.
    """
    end = start + timedelta(days=days)

    def walk(include_expected: bool) -> tuple[list[dict[str, object]], date | None, Decimal]:
        balance, lowest, short_on, rows = opening, opening, None, []
        for offset in range(days + 1):
            day = start + timedelta(days=offset)

            def on_day(due: date, today: date = day) -> bool:
                return due == today or (today == start and due < today)

            money_in = sum((
                f.amount for f in funding if on_day(f.on)
                and (f.status in COUNTED_FUNDING or include_expected)
            ), ZERO)
            out = [o for o in outflows if on_day(o.due_on)]
            money_out = sum((o.amount for o in out), ZERO)
            balance += money_in - money_out
            lowest = min(lowest, balance)
            if balance < 0 and short_on is None:
                short_on = day
            if money_in or out:
                rows.append({"date": day, "in": money_in, "out": money_out, "balance": balance,
                             "items": [o.label for o in out]})
        return rows, short_on, lowest

    rows, short_on, lowest = walk(False)
    _, _, hopeful = walk(True)
    expected = sum((f.amount for f in funding if f.status == "EXPECTED" and f.on <= end), ZERO)
    return Runway(
        opening, short_on, lowest, max(-lowest, ZERO), expected, max(-hopeful, ZERO), tuple(rows),
        trace("opening + counted funding - due payments, per day",
              {"opening": opening, "start": start, "days": days,
               "counted_statuses": list(COUNTED_FUNDING)},
              {"lowest_balance": lowest, "first_shortfall_on": short_on}),
    )


@dataclass(frozen=True, slots=True)
class Obligation:
    id: object
    type: str  # VENDOR_BILL | PAYROLL | OUTPUT_GST | OTHER
    label: str
    amount: Decimal
    due_on: date
    vendor_id: object | None = None
    credit_stop: bool = False  # the vendor stops supply when payment is late
    blocked_tasks: int = 0  # open tasks waiting on this vendor's material
    blocked_sites: int = 0
    delay_cost_per_day: Decimal = ZERO


@dataclass(frozen=True, slots=True)
class Ranked:
    obligation: Obligation
    score: Decimal
    suggested_partial: Decimal | None
    formula_trace_json: Trace


TYPE_WEIGHT: Mapping[str, Decimal] = {
    "PAYROLL": Decimal(100), "OUTPUT_GST": Decimal(60), "VENDOR_BILL": Decimal(20),
}


def rank_obligations(
    items: Sequence[Obligation], today: date, *, petty_cash_threshold: Decimal,
    partial_pay_pct: Decimal,
) -> list[Ranked]:
    """Order by blast radius: how much work stops if this is not paid.

    Amounts below the petty-cash threshold are left out; they are paid from site cash. A
    credit-stop vendor gets a part-payment suggestion, since that is often enough to restart supply.
    """
    ranked = []
    for item in items:
        if item.amount < petty_cash_threshold:
            continue
        overdue = max((today - item.due_on).days, 0)
        blast = Decimal(item.blocked_tasks * 10 + item.blocked_sites * 15)
        stop = Decimal(40) if item.credit_stop else ZERO
        score = (
            TYPE_WEIGHT.get(item.type, Decimal(10)) + blast + stop + Decimal(min(overdue, 30))
            + min(item.delay_cost_per_day / 1000, Decimal(50))
        )
        partial = (
            q(item.amount * partial_pay_pct / HUNDRED)
            if item.type == "VENDOR_BILL" and item.credit_stop else None
        )
        ranked.append(Ranked(item, q(score, 1), partial, trace(
            "type + 10*tasks + 15*sites + 40 if credit stop + overdue days + delay cost / 1000",
            {"type": item.type, "blocked_tasks": item.blocked_tasks,
             "blocked_sites": item.blocked_sites, "credit_stop": item.credit_stop,
             "overdue_days": overdue, "delay_cost_per_day": item.delay_cost_per_day,
             "partial_pay_pct": partial_pay_pct}, q(score, 1),
        )))
    return sorted(ranked, key=lambda r: (-r.score, r.obligation.due_on, str(r.obligation.id)))
