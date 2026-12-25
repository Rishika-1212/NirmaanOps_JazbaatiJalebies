"""Funding, payment obligations and the cash runway."""

from __future__ import annotations
from app.application.notifications import format_payday_alert

from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from app.application.command_router import command, query
from app.application.context import Ctx, Done
from app.application.errors import conflict, invalid
from app.application.people import payroll_lines
from app.application.ports import Page, Row
from app.application.principal import MONEY
from app.application.schemas import Money, Name, PageParams, Percent, Strict
from app.domain import cash
from app.domain.common import ZERO, q


class FundingCreate(Strict):
    project_id: UUID
    kind: Literal["TRANCHE", "RA_BILL"] = "TRANCHE"
    amount: Money | None = None  # for TRANCHE
    gross_ex_gst: Money | None = None  # for RA_BILL, with the fields below
    gst_pct: Percent = Field(default="18", validate_default=True)  # type: ignore
    retention_pct: Percent = Field(default="0", validate_default=True)  # type: ignore
    tds_pct: Percent = Field(default="0", validate_default=True)  # type: ignore
    advance_recovery: Money = Field(default="0", validate_default=True)  # type: ignore
    invoice_date: date | None = None
    status: Literal["EXPECTED", "VERIFIED", "RECEIVED"] = "EXPECTED"
    expected_on: date


class FundingStatus(Strict):
    funding_id: UUID
    status: Literal["EXPECTED", "VERIFIED", "RECEIVED"]
    received_on: date | None = None


class ObligationCreate(Strict):
    label: Name
    amount: Annotated[Money, Field(gt=0)]
    due_on: date
    vendor_id: UUID | None = None
    site_id: UUID | None = None


class ObligationPay(Strict):
    obligation_id: UUID
    amount: Annotated[Money, Field(gt=0)]
    paid_on: date


@command("funding.create", FundingCreate, MONEY)
async def create_funding(ctx: Ctx, p: FundingCreate) -> Done:
    await ctx.ref("projects", p.project_id)
    split = None
    if p.kind == "RA_BILL":
        if p.gross_ex_gst is None:
            raise invalid("gross_ex_gst", "is needed for an RA bill")
        split = cash.split_ra_bill(
            p.gross_ex_gst, p.gst_pct, p.invoice_date or ctx.today, retention_pct=p.retention_pct,
            tds_pct=p.tds_pct, advance_recovery=p.advance_recovery)
        amount = split.cash_in
    elif p.amount is None:
        raise invalid("amount", "is needed")
    else:
        amount = p.amount
    row = await ctx.tx.insert(
        "funding_tranches", project_id=p.project_id, kind=p.kind, amount=amount, status=p.status,
        expected_on=p.expected_on, gross_ex_gst=p.gross_ex_gst, created_by=ctx.principal.user_id,
        received_on=p.expected_on if p.status == "RECEIVED" else None,
        breakdown={} if split is None else {
            "net_ra": split.net_ra, "output_gst_payable": split.output_gst_payable,
            "formula_trace_json": split.formula_trace_json},
    )
    if split is not None and split.output_gst_payable:
        await ctx.tx.insert(
            "payment_obligations", type="OUTPUT_GST", label="Output GST Payable",
            amount=split.output_gst_payable, due_on=split.gst_due_on, ref_type="funding",
            ref_id=row["id"])
    await ctx.record("funding_tranche", row["id"], row)
    return Done(row, 201)


@command("funding.set_status", FundingStatus, MONEY)
async def set_funding_status(ctx: Ctx, p: FundingStatus) -> Done:
    before = await ctx.ref("funding_tranches", p.funding_id, lock=True)
    received = (p.received_on or ctx.today) if p.status == "RECEIVED" else None
    if received and received > ctx.today:
        raise invalid("received_on", "is in the future")
    after = await ctx.tx.update("funding_tranches", p.funding_id, status=p.status,
                                received_on=received)
    await ctx.record("funding_tranche", p.funding_id, after, before=before)
    return Done(after)


@command("obligation.create", ObligationCreate, MONEY)
async def create_obligation(ctx: Ctx, p: ObligationCreate) -> Done:
    if p.vendor_id:
        await ctx.ref("vendors", p.vendor_id)
    if p.site_id:
        await ctx.ref("sites", p.site_id)
    row = await ctx.tx.insert("payment_obligations", type="OTHER", **p.model_dump())
    await ctx.record("payment_obligation", row["id"], row, site_id=p.site_id)
    return Done(row, 201)


@command("obligation.pay", ObligationPay, MONEY)
async def pay_obligation(ctx: Ctx, p: ObligationPay) -> Done:
    """Record a payment made outside the app. This does not move any money."""
    before = await ctx.ref("payment_obligations", p.obligation_id, lock=True)
    paid = before["paid_amount"] + p.amount
    if before["status"] == "PAID" or paid > before["amount"]:
        raise conflict("OVERPAID", "This is more than what is still owed.")
    if p.paid_on > ctx.today:
        raise invalid("paid_on", "is in the future")
    after = await ctx.tx.update(
        "payment_obligations", p.obligation_id, paid_amount=paid, paid_on=p.paid_on,
        status="PAID" if paid == before["amount"] else "OPEN")
    await ctx.record("payment_obligation", p.obligation_id, after, before=before,
                     site_id=before["site_id"])
    payee_label = str(before.get("payee_name") or before.get("description") or before.get("title") or "Team Member")
    alert_body = format_payday_alert(
        worker_name=payee_label,
        amount=p.amount,
        obligation_id=str(p.obligation_id)[:8],
    )
    await ctx.tx.insert("whatsapp_outbound", user_id=ctx.principal.user_id, body=alert_body)
    return Done(after)


async def cash_position(ctx: Ctx) -> Decimal:
    """Opening cash plus money received, less money paid."""
    received = await ctx.tx.totals("funding_tranches", ["amount"], where={
        "status": "RECEIVED", "received_on__lte": ctx.today})
    paid = await ctx.tx.totals("payment_obligations", ["paid_amount"])
    return (await ctx.assumption("opening_cash") + (received[0]["amount"] if received else ZERO)
            - (paid[0]["paid_amount"] if paid else ZERO))


async def cash_flows(ctx: Ctx, days: int) -> tuple[list[cash.Funding], list[cash.Outflow]]:
    funding = [
        cash.Funding(f["id"], f["amount"], f["status"], f["expected_on"])
        for f in await ctx.tx.find("funding_tranches", {"status__ne": "RECEIVED"})
    ]
    out = [
        cash.Outflow(o["id"], o["label"], o["amount"] - o["paid_amount"], o["due_on"])
        for o in await ctx.tx.find("payment_obligations", {"status": "OPEN"})
    ]
    return funding, out + await _future_wages(ctx, days)


async def _future_wages(ctx: Ctx, days: int) -> list[cash.Outflow]:
    """Wages earned but not closed, then an estimate from the last 14 days of attendance."""
    settings = await ctx.settings()
    cycle = settings["payroll_cycle"]
    dates = cash.payroll_dates(cycle, settings["payroll_day"], ctx.today,
                               ctx.today + timedelta(days=days))
    if not dates:
        return []
    last = await ctx.tx.find("payroll_runs", {}, order="to_date", desc=True, limit=1)
    since = last[0]["to_date"] + timedelta(days=1) if last else ctx.today - timedelta(days=30)
    earned = sum((x["net_payable"] for x in await payroll_lines(ctx, since, ctx.today)), ZERO)
    recent = sum((x["labour_cost"] for x in await payroll_lines(
        ctx, ctx.today - timedelta(days=13), ctx.today)), ZERO)
    per_day = recent / 14
    flows, previous = [], ctx.today
    for index, on in enumerate(dates):
        amount = q(per_day * (on - previous).days + (earned if index == 0 else ZERO))
        if amount > 0:
            flows.append(cash.Outflow(f"wages:{on}", f"Wages (estimate) {on}", amount, on))
        previous = on
    return flows


@query(MONEY)
async def cash_runway(ctx: Ctx, days: int = 30) -> Row:
    funding, out = await cash_flows(ctx, days)
    result = cash.runway(await cash_position(ctx), funding, out, ctx.today, days)
    return {
        "as_of": ctx.today, "days": days, "opening": result.opening,
        "first_shortfall_on": result.first_shortfall_on, "shortfall": result.shortfall,
        "lowest_balance": result.lowest_balance,
        "expected_not_counted": result.expected_not_counted,
        "shortfall_if_expected_arrives": result.shortfall_if_expected_arrives,
        "timeline": result.days, "formula_trace_json": result.formula_trace_json,
    }


@query(MONEY)
async def obligation_ranking(ctx: Ctx) -> Row:
    """Open payments, ordered by how much work stops if they are not made."""
    settings = await ctx.settings()
    open_tasks = await ctx.tx.find("tasks", {"status__in": ["PLANNED", "ACTIVE", "ON_HOLD"]})
    vendors = {v["id"]: v for v in await ctx.tx.find("vendors")}
    waiting: dict[UUID, set[tuple[UUID, str]]] = {}
    for po in await ctx.tx.find("purchase_orders", {"status__in": ["OPEN", "PARTIAL"]}):
        for line in await ctx.tx.find("po_lines", {"po_id": po["id"]}):
            if line["received_qty"] < line["qty"]:
                waiting.setdefault(po["vendor_id"], set()).add(
                    (po["site_id"], str(line["material_id"])))
    items = []
    for o in await ctx.tx.find("payment_obligations", {"status": "OPEN"}):
        needs = waiting.get(o["vendor_id"], set())
        hit = [t for t in open_tasks if any(
            t["site_id"] == site and material in t["materials"] for site, material in needs)]
        vendor = vendors.get(o["vendor_id"])
        items.append(cash.Obligation(
            o["id"], o["type"], o["label"], o["amount"] - o["paid_amount"], o["due_on"],
            o["vendor_id"], bool(vendor and vendor["credit_stop"]), len(hit),
            len({t["site_id"] for t in hit}),
            sum((t["delay_cost_per_day"] for t in hit), ZERO)))
    ranked = cash.rank_obligations(
        items, ctx.today, petty_cash_threshold=Decimal(settings["petty_cash_threshold"]),
        partial_pay_pct=Decimal(settings["partial_pay_pct"]))
    return {"items": [{
        "id": r.obligation.id, "type": r.obligation.type, "label": r.obligation.label,
        "amount": r.obligation.amount, "due_on": r.obligation.due_on, "score": r.score,
        "blocked_tasks": r.obligation.blocked_tasks, "blocked_sites": r.obligation.blocked_sites,
        "credit_stop": r.obligation.credit_stop, "suggested_partial": r.suggested_partial,
        "formula_trace_json": r.formula_trace_json,
    } for r in ranked], "left_out_below": settings["petty_cash_threshold"]}


@query(MONEY)
async def funding(ctx: Ctx, page: PageParams, status: str | None = None) -> Page:
    return await ctx.page("funding_tranches", {"status": status}, page)


@query(MONEY)
async def obligations(ctx: Ctx, page: PageParams, status: str | None = None) -> Page:
    return await ctx.page("payment_obligations", {"status": status}, page)
