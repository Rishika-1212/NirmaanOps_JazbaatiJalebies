"""Purchase orders, receipts, vendor reliability and bills."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from pydantic import Field, StringConstraints

from app.application.command_router import command, query
from app.application.context import IST, Ctx, Done
from app.application.errors import conflict, invalid
from app.application.media import check_reuse, earlier_uses
from app.application.ports import Page, Row
from app.application.principal import ALL, FINANCE, MANAGERS, STORE
from app.application.review import raise_signal
from app.application.schemas import Money, Name, PageParams, Strict, Text
from app.application.stock import StockLine, StockWriter, base_qty, handshake_ok
from app.domain import pricing, reliability
from app.domain.common import ZERO, q
from app.domain.inventory import EventType
from app.domain.risk import correlation_key

InvoiceNo = Annotated[str, StringConstraints(min_length=1, max_length=50)]


class PricedLine(StockLine):
    rate: Money  # per ``unit`` as written on the paper, excluding GST


class PoCreate(Strict):
    site_id: UUID
    vendor_id: UUID
    eta: date | None = None
    note: Text | None = None
    lines: Annotated[list[PricedLine], Field(min_length=1, max_length=100)]


class PoEta(Strict):
    po_id: UUID
    eta: date


class PoRef(Strict):
    po_id: UUID


class ReceiptCreate(Strict):
    site_id: UUID
    vendor_id: UUID | None = None
    po_id: UUID | None = None
    challan_no: Name | None = None
    received_on: date | None = None
    lines: Annotated[list[StockLine], Field(min_length=1, max_length=100)]
    media_ids: Annotated[list[UUID], Field(max_length=20)] = []
    handshake_id: UUID | None = None


class ReceiptRef(Strict):
    receipt_id: UUID


class BillCreate(Strict):
    site_id: UUID
    vendor_id: UUID
    po_id: UUID | None = None
    invoice_no: InvoiceNo
    invoice_date: date
    lines: Annotated[list[PricedLine], Field(min_length=1, max_length=100)]
    gst_amount: Money
    other_charges: Money = Field(default="0", validate_default=True)  # type: ignore
    media_id: UUID | None = None


class BillDecision(Strict):
    bill_id: UUID
    note: Text | None = None


# ---- purchase orders

async def _per_stock_unit(ctx: Ctx, line: PricedLine) -> tuple[Decimal, Decimal]:
    """Quantity and rate in the material's stock unit. ₹400 a bag of 50 kg is ₹8 a kg."""
    qty, _ = await base_qty(ctx, line.material_id, line.qty, line.unit)
    return qty, line.qty * line.rate / qty


@command("po.create", PoCreate, MANAGERS)
async def create_po(ctx: Ctx, p: PoCreate) -> Done:
    await ctx.ref("sites", p.site_id)
    await ctx.ref("vendors", p.vendor_id)
    po = await ctx.tx.insert("purchase_orders", site_id=p.site_id, vendor_id=p.vendor_id,
                             eta=p.eta, note=p.note, created_by=ctx.principal.user_id)
    lines = []
    for line in p.lines:
        qty, rate = await _per_stock_unit(ctx, line)
        lines.append(await ctx.tx.insert("po_lines", po_id=po["id"], material_id=line.material_id,
                                         qty=qty, rate=q(rate)))
    body = {**po, "lines": lines}
    await ctx.record("purchase_order", po["id"], body, site_id=p.site_id)
    return Done(body, 201)


async def _open_po(ctx: Ctx, po_id: UUID) -> Row:
    po = await ctx.ref("purchase_orders", po_id, lock=True)
    if po["status"] not in ("OPEN", "PARTIAL"):
        raise conflict("ORDER_CLOSED", "This order is already closed.")
    return po


@command("po.set_eta", PoEta, MANAGERS)
async def set_eta(ctx: Ctx, p: PoEta) -> Done:
    before = await _open_po(ctx, p.po_id)
    after = await ctx.tx.update("purchase_orders", p.po_id, eta=p.eta)
    await ctx.record("purchase_order", p.po_id, after, before=before, site_id=before["site_id"])
    return Done(after)


@command("po.cancel", PoRef, MANAGERS)
async def cancel_po(ctx: Ctx, p: PoRef) -> Done:
    before = await _open_po(ctx, p.po_id)
    after = await ctx.tx.update("purchase_orders", p.po_id, status="CANCELLED")
    await ctx.record("purchase_order", p.po_id, after, before=before, site_id=before["site_id"])
    return Done(after)


# ---- receipts

@command("receipt.create", ReceiptCreate, STORE, draftable=True)
async def create_receipt(ctx: Ctx, p: ReceiptCreate) -> Done:
    """Stock goes on the books at once. It counts as verified only with proof."""
    await ctx.ref("sites", p.site_id)
    if p.vendor_id is not None:
        await ctx.ref("vendors", p.vendor_id)
    po = await _open_po(ctx, p.po_id) if p.po_id else None
    if po is not None and po["site_id"] != p.site_id:
        raise invalid("po_id", "is for a different site")
    received_on = p.received_on or ctx.occurred_at.astimezone(IST).date()
    if received_on > ctx.today:
        raise invalid("received_on", "is in the future")
    fresh_photo = False
    for media_id in p.media_ids:
        media = await ctx.ref("media_assets", media_id)
        if media["status"] != "READY":
            raise conflict("UPLOAD_NOT_READY", "A photo has not finished uploading.")
        # A photo used before, or a copy of one, proves nothing about this delivery.
        if media["phash"] and not await earlier_uses(ctx, media):
            fresh_photo = True
    shaken = await handshake_ok(ctx, p.handshake_id, "PO_DELIVERY", p.po_id) if (
        p.handshake_id and p.po_id) else False
    verified = shaken or fresh_photo
    receipt = await ctx.tx.insert(
        "receipts", site_id=p.site_id, vendor_id=p.vendor_id or (po and po["vendor_id"]),
        po_id=p.po_id, challan_no=p.challan_no, received_on=received_on,
        status="VERIFIED" if verified else "UNVERIFIED", created_by=ctx.principal.user_id,
    )
    amounts: dict[UUID, Decimal] = {}
    for line in p.lines:
        qty, _ = await base_qty(ctx, line.material_id, line.qty, line.unit)
        amounts[line.material_id] = amounts.get(line.material_id, ZERO) + qty
    writer = await StockWriter.lock(ctx, [(p.site_id, m) for m in amounts])
    lines = []
    for material_id, qty in amounts.items():
        lines.append(await ctx.tx.insert("receipt_lines", receipt_id=receipt["id"],
                                         material_id=material_id, qty=qty))
        await writer.post(EventType.RECEIPT, qty, p.site_id, material_id, verified=verified,
                          ref_type="receipt", ref_id=receipt["id"])
    for media_id in p.media_ids:
        link = await ctx.tx.insert(
            "evidence_links", media_id=media_id, entity_type="receipt", entity_id=receipt["id"],
            site_id=p.site_id, created_by=ctx.principal.user_id)
        await check_reuse(ctx, link)
    if po is not None:
        await _receive_against_po(ctx, po, receipt, amounts)
    body = {**receipt, "lines": lines}
    await ctx.record("receipt", receipt["id"], body, site_id=p.site_id)
    return Done(body, 201)


async def _receive_against_po(ctx: Ctx, po: Row, receipt: Row, got: dict[UUID, Decimal]) -> None:
    lines = await ctx.tx.find("po_lines", {"po_id": po["id"]}, lock=True)
    known = {line["material_id"] for line in lines}
    for material_id, qty in got.items():
        left = qty
        mine = [line for line in lines if line["material_id"] == material_id]
        for index, line in enumerate(mine):
            room = max(line["qty"] - line["received_qty"], ZERO)
            take = left if index == len(mine) - 1 else min(left, room)
            line["received_qty"] += take
            left -= take
            await ctx.tx.update("po_lines", line["id"], received_qty=line["received_qty"])
        extra = sum((max(x["received_qty"] - x["qty"], ZERO) for x in mine), ZERO)
        if material_id not in known or extra > 0:
            await raise_signal(
                ctx, type="QTY_OVER_ORDER", severity="REVIEW", site_id=po["site_id"],
                key=correlation_key(po["site_id"], material_id=material_id),
                dedupe_key=f"over:{receipt['id']}:{material_id}",
                message="More was received than was ordered. Please check the challan.",
                facts={"po_id": po["id"], "receipt_id": receipt["id"],
                       "extra_qty": extra or qty},
            )
    full = all(line["received_qty"] >= line["qty"] for line in lines)
    await ctx.tx.update("purchase_orders", po["id"], status="RECEIVED" if full else "PARTIAL")


@command("receipt.verify", ReceiptRef, STORE)
async def verify_receipt(ctx: Ctx, p: ReceiptRef) -> Done:
    """Mark a receipt as proven once a photo is attached or someone else has checked it."""
    before = await ctx.ref("receipts", p.receipt_id, lock=True)
    if before["status"] == "VERIFIED":
        raise conflict("ALREADY_VERIFIED", "This receipt is already verified.")
    if ctx.principal.user_id is not None:
        await ctx.check_not_own_work(before["created_by"])
    lines = await ctx.tx.find("receipt_lines", {"receipt_id": p.receipt_id})
    writer = await StockWriter.lock(ctx, [(before["site_id"], x["material_id"]) for x in lines])
    for line in lines:
        balance = writer.balance(before["site_id"], line["material_id"])
        # Some of it may have been used already; only what is still there can be verified.
        qty = min(line["qty"], balance.book - balance.verified)
        if qty > 0:
            await writer.post(EventType.RECEIPT_VERIFIED, qty, before["site_id"],
                              line["material_id"], ref_type="receipt", ref_id=before["id"])
    after = await ctx.tx.update("receipts", before["id"], status="VERIFIED")
    await ctx.record("receipt", before["id"], after, before=before, site_id=before["site_id"])
    return Done(after)


# ---- bills

async def _price_points(ctx: Ctx, material_id: UUID, before: date) -> list[pricing.PricePoint]:
    """Approved purchases of this material in the last 30 days."""
    bills = {b["id"]: b for b in await ctx.tx.find("bills", {
        "status": "APPROVED", "invoice_date__gte": before - timedelta(days=pricing.WINDOW_DAYS),
        "invoice_date__lte": before,
    })}
    if not bills:
        return []
    lines = await ctx.tx.find("bill_lines", {"material_id": material_id,
                                             "bill_id__in": list(bills)})
    return [pricing.PricePoint(bills[x["bill_id"]]["vendor_id"], x["rate"],
                               bills[x["bill_id"]]["invoice_date"]) for x in lines]


async def _contracted(ctx: Ctx, vendor_id: UUID, material_id: UUID, on: date) -> Decimal | None:
    rows = await ctx.tx.find("contract_rates", {
        "vendor_id": vendor_id, "material_id": material_id, "valid_from__lte": on,
    }, order="valid_from", desc=True)
    live = [r for r in rows if r["valid_to"] is None or r["valid_to"] >= on]
    return live[0]["contracted_rate"] if live else None


@command("bill.create", BillCreate, FINANCE, draftable=True)
async def create_bill(ctx: Ctx, p: BillCreate) -> Done:
    await ctx.ref("sites", p.site_id)
    vendor = await ctx.ref("vendors", p.vendor_id)
    if p.po_id and (await ctx.ref("purchase_orders", p.po_id))["vendor_id"] != p.vendor_id:
        raise invalid("po_id", "belongs to a different vendor")
    if p.invoice_date > ctx.today:
        raise invalid("invoice_date", "is in the future")
    media = await ctx.ref("media_assets", p.media_id) if p.media_id else None
    org = await ctx.tx.get("orgs", ctx.principal.org_id)
    own_state = (org or {}).get("tally_map", {}).get("company_state_code")
    # Without both states the split is unknown, so same-state is used and shown for review.
    tax = pricing.split_gst(p.gst_amount, vendor["state_code"] or own_state or "",
                            own_state or vendor["state_code"] or "")
    # Amounts come from the paper's own quantity and rate, so rounding a per-kg rate cannot
    # change the bill.
    amounts = [q(x.qty * x.rate) for x in p.lines]
    subtotal = sum(amounts, ZERO)
    bill = await ctx.tx.insert(
        "bills", vendor_id=p.vendor_id, site_id=p.site_id, po_id=p.po_id, invoice_no=p.invoice_no,
        invoice_date=p.invoice_date, subtotal=subtotal, other_charges=p.other_charges,
        cgst=tax.cgst, sgst=tax.sgst, igst=tax.igst,
        total=subtotal + p.other_charges + p.gst_amount, media_id=p.media_id,
        file_sha256=media["sha256"] if media else None, created_by=ctx.principal.user_id,
    )
    lines = []
    for line, amount in zip(p.lines, amounts, strict=True):
        qty, rate = await _per_stock_unit(ctx, line)
        lines.append(await ctx.tx.insert("bill_lines", bill_id=bill["id"], qty=qty, rate=q(rate),
                                         material_id=line.material_id, amount=amount))
    await check_bill(ctx, bill, lines)
    body = {**bill, "lines": await ctx.tx.find("bill_lines", {"bill_id": bill["id"]})}
    await ctx.record("bill", bill["id"], body, site_id=p.site_id)
    return Done(body, 201)


async def check_bill(ctx: Ctx, bill: Row, lines: list[Row]) -> None:
    """Duplicate, price and three-way checks. Signals ask for a look; nothing is blocked."""
    key = correlation_key(bill_id=bill["id"])
    common = {"key": key, "site_id": bill["site_id"], "financial": True}

    def facts_of(b: Row) -> pricing.BillFacts:
        return pricing.BillFacts(b["id"], b["vendor_id"], b["site_id"], b["invoice_no"],
                                 b["invoice_date"], b["total"], b["created_at"], b["file_sha256"])

    others = await ctx.tx.find("bills", {"vendor_id": bill["vendor_id"],
                                         "status__ne": "REJECTED"}, desc=True, limit=1000)
    if bill["file_sha256"]:
        seen = {o["id"] for o in others}
        others += [o for o in await ctx.tx.find("bills", {"file_sha256": bill["file_sha256"],
                                                         "status__ne": "REJECTED"})
                   if o["id"] not in seen]
    text = {
        "SAME_FILE": "The same file is attached to another bill.",
        "SAME_INVOICE": "This vendor already has a bill with this invoice number.",
        "SIMILAR_BILL": "Another bill from this vendor has nearly the same amount and date.",
        "SPLIT_BILL": "Several bills in 24 hours are together above the approval limit.",
    }
    limit = await ctx.assumption("split_bill_threshold")
    for found in pricing.find_duplicates(facts_of(bill), [facts_of(o) for o in others], limit):
        await raise_signal(
            ctx, type=found.kind, severity=found.severity, message=text[found.kind],
            dedupe_key=f"{found.kind}:{bill['id']}",
            facts={"bill_id": bill["id"], "other_bill_ids": found.other_ids,
                   "formula_trace_json": found.formula_trace_json}, **common,
        )
    for line in lines:
        await _check_line(ctx, bill, line, common)


async def _check_line(ctx: Ctx, bill: Row, line: Row, common: dict[str, Any]) -> None:
    material_id = line["material_id"]
    points = await _price_points(ctx, material_id, bill["invoice_date"])
    checked = pricing.check_price(
        line["rate"], points, bill["vendor_id"], bill["invoice_date"],
        await _contracted(ctx, bill["vendor_id"], material_id, bill["invoice_date"]),
    )
    result: dict[str, Any] = {
        "severity": checked.severity, "deviation_pct": checked.deviation_pct,
        "baseline_rate": checked.baseline.rate, "source": checked.baseline.source,
        "points": checked.baseline.n, "formula_trace_json": checked.formula_trace_json,
    }
    if pricing.isolation_forest_allowed(len(points)):
        # Advisory only: shown next to the check and never raised as a signal by itself.
        result["unusual_pattern_advisory"] = ctx.services.anomaly.is_outlier(
            [p.rate_ex_gst for p in points], line["rate"])
    await ctx.tx.update("bill_lines", line["id"], price_check=result)
    if checked.severity:
        await raise_signal(
            ctx, type="PRICE", severity=checked.severity,
            message="The rate is higher than usual for this material." if (
                checked.severity == "REVIEW") else "The rate is unusual for this material.",
            dedupe_key=f"price:{line['id']}",
            facts={"bill_id": bill["id"], "material_id": material_id, **result}, **common,
        )
    if bill["po_id"]:
        ordered = await ctx.tx.find("po_lines", {"po_id": bill["po_id"],
                                                 "material_id": material_id})
        billed = await _billed_qty(ctx, bill["po_id"], material_id)
        received = sum((x["received_qty"] for x in ordered), ZERO)
        if billed > received:
            await raise_signal(
                ctx, type="BILLED_OVER_RECEIVED", severity="REVIEW",
                message="More is billed than was received on this order.",
                dedupe_key=f"billed:{line['id']}",
                facts={"bill_id": bill["id"], "material_id": material_id, "billed_qty": billed,
                       "received_qty": received}, **common,
            )


async def _billed_qty(ctx: Ctx, po_id: UUID, material_id: UUID) -> Decimal:
    bills = await ctx.tx.find("bills", {"po_id": po_id, "status__ne": "REJECTED"})
    rows = await ctx.tx.totals("bill_lines", ["qty"], where={
        "material_id": material_id, "bill_id__in": [b["id"] for b in bills]})
    return rows[0]["qty"] if rows else ZERO


@command("bill.approve", BillDecision, FINANCE)
async def approve_bill(ctx: Ctx, p: BillDecision) -> Done:
    before = await ctx.ref("bills", p.bill_id, lock=True)
    if before["status"] != "SUBMITTED":
        raise conflict("ALREADY_DECIDED", "This bill was already decided.")
    override = await ctx.check_not_own_work(before["created_by"])
    vendor = await ctx.ref("vendors", before["vendor_id"])
    after = await ctx.tx.update(
        "bills", p.bill_id, status="APPROVED", decided_by=ctx.principal.user_id,
        decided_at=ctx.now, decision_note=p.note, sod_override=override,
    )
    await ctx.tx.insert(
        "payment_obligations", type="VENDOR_BILL", label=f"{vendor['name']} {before['invoice_no']}",
        amount=before["total"], vendor_id=before["vendor_id"], site_id=before["site_id"],
        due_on=before["invoice_date"] + timedelta(days=vendor["credit_days"]), ref_type="bill",
        ref_id=p.bill_id,
    )
    await ctx.record("bill", p.bill_id, after, before=before, site_id=before["site_id"])
    return Done(after)


@command("bill.reject", BillDecision, FINANCE)
async def reject_bill(ctx: Ctx, p: BillDecision) -> Done:
    if not p.note:
        raise invalid("note", "is needed to reject a bill")
    before = await ctx.ref("bills", p.bill_id, lock=True)
    if before["status"] != "SUBMITTED":
        raise conflict("ALREADY_DECIDED", "This bill was already decided.")
    after = await ctx.tx.update("bills", p.bill_id, status="REJECTED", decision_note=p.note,
                                decided_by=ctx.principal.user_id, decided_at=ctx.now)
    await ctx.record("bill", p.bill_id, after, before=before, site_id=before["site_id"])
    return Done(after)


# ---- reads

@query(ALL)
async def purchase_orders(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                          status: str | None = None) -> Page:
    return await ctx.page("purchase_orders", {**ctx.scope(site_id), "status": status}, page)


@query(ALL)
async def po_detail(ctx: Ctx, po_id: UUID) -> Row:
    po = await ctx.ref("purchase_orders", po_id)
    return {**po, "lines": await ctx.tx.find("po_lines", {"po_id": po_id})}


@query(ALL)
async def receipts(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                   status: str | None = None) -> Page:
    return await ctx.page("receipts", {**ctx.scope(site_id), "status": status}, page)


@query(ALL)
async def receipt_detail(ctx: Ctx, receipt_id: UUID) -> Row:
    row = await ctx.ref("receipts", receipt_id)
    return {
        **row, "lines": await ctx.tx.find("receipt_lines", {"receipt_id": receipt_id}),
        "evidence": await ctx.tx.find("evidence_links", {"entity_type": "receipt",
                                                         "entity_id": receipt_id}),
    }


@query(FINANCE)
async def bills(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                status: str | None = None, vendor_id: UUID | None = None) -> Page:
    return await ctx.page(
        "bills", {**ctx.scope(site_id), "status": status, "vendor_id": vendor_id}, page)


@query(FINANCE)
async def bill_detail(ctx: Ctx, bill_id: UUID) -> Row:
    bill = await ctx.ref("bills", bill_id)
    key = correlation_key(bill_id=bill_id)
    return {**bill, "lines": await ctx.tx.find("bill_lines", {"bill_id": bill_id}),
            "signals": await ctx.tx.find("risk_signals", {"correlation_key": key})}


@query(FINANCE)
async def vendor_reliability(ctx: Ctx, vendor_id: UUID) -> Row:
    """On-time and fill record, and the landed rate of each material bought against an order."""
    await ctx.ref("vendors", vendor_id)
    drops, landed = [], []
    orders = await ctx.tx.find("purchase_orders", {
        "vendor_id": vendor_id, "status__in": ["PARTIAL", "RECEIVED"]}, desc=True, limit=200)
    for po in orders:
        lines = await ctx.tx.find("po_lines", {"po_id": po["id"]})
        got = await ctx.tx.find("receipts", {"po_id": po["id"]}, order="received_on", desc=True)
        if po["eta"] is not None and got:
            drops.append(reliability.Drop(
                sum((x["qty"] for x in lines), ZERO), sum((x["received_qty"] for x in lines), ZERO),
                po["eta"], got[0]["received_on"]))
        for bill in await ctx.tx.find("bills", {"po_id": po["id"], "status": "APPROVED"}):
            billed = await ctx.tx.find("bill_lines", {"bill_id": bill["id"]})
            for line in billed:
                accepted = sum((x["received_qty"] for x in lines
                                if x["material_id"] == line["material_id"]), ZERO)
                if accepted <= 0 or not bill["subtotal"]:
                    continue
                freight = q(bill["other_charges"] * line["amount"] / bill["subtotal"])
                rate, how = reliability.landed_rate(
                    line["rate"], line["qty"], min(accepted, line["qty"]), freight)
                landed.append({"bill_id": bill["id"], "material_id": line["material_id"],
                               "rate": line["rate"], "landed_rate": rate,
                               "formula_trace_json": how})
    score = reliability.reliability(drops)
    return {"vendor_id": vendor_id, "status": score.status, "drops": score.drops,
            "on_time_pct": score.on_time_pct, "fill_pct": score.fill_pct,
            "formula_trace_json": score.formula_trace_json, "landed_rates": landed}


