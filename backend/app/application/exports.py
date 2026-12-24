"""Tally exports: seven checks first, then the file, then Tally's answer."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Annotated, Any
from uuid import UUID

from pydantic import Field

from app.application.command_router import Application, command, query
from app.application.context import Ctx, Done
from app.application.errors import AppError, conflict, forbidden, not_found
from app.application.ports import Page, Row
from app.application.principal import MONEY, Principal
from app.application.schemas import PageParams, Strict
from app.domain.common import ZERO, gstin_valid

LEDGERS = ("purchase_ledger", "input_cgst_ledger", "input_sgst_ledger", "input_igst_ledger",
           "round_off_ledger")
GSTIN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]")


class ExportCreate(Strict):
    bill_ids: Annotated[list[UUID], Field(min_length=1, max_length=500)]


class ExportResult(Strict):
    export_id: UUID
    result: dict[str, Any]


def preflight(tally_map: Row, bills: Sequence[Row], vendors: dict[UUID, Row],
              exported: set[UUID]) -> list[Row]:
    """All seven checks, each with the bills that fail it."""
    own_state = tally_map.get("company_state_code")
    mapped = tally_map.get("vendor_ledgers", {})

    def failing(test: Any) -> list[UUID]:
        return [b["id"] for b in bills if not test(b, vendors[b["vendor_id"]])]

    def right_tax(b: Row, v: Row) -> bool:
        if not b["cgst"] and not b["sgst"] and not b["igst"]:
            return True
        if not own_state:
            return True  # reported once, by the first check
        if (v["state_code"] or own_state) == own_state:
            return b["igst"] == 0 and abs(b["cgst"] - b["sgst"]) <= 1
        return b["cgst"] == 0 and b["sgst"] == 0

    checks: list[tuple[str, bool, list[UUID]]] = [
        ("company_and_ledgers_mapped",
         all(tally_map.get(k) for k in ("company_name", "company_state_code", *LEDGERS)), []),
        ("bills_approved", True, failing(lambda b, v: b["status"] == "APPROVED")),
        ("vendor_ledgers_mapped", True, failing(lambda b, v: mapped.get(str(v["id"])))),
        ("vendor_gstin_valid", True, failing(lambda b, v: (
            gstin_valid(v["gstin"] or "") and (v["gstin"] or "")[:2] == v["state_code"])
            or b["cgst"] + b["sgst"] + b["igst"] == 0)),
        ("tax_split_matches_state", True, failing(right_tax)),
        ("totals_balance", True, failing(lambda b, v: b["total"] == (
            b["subtotal"] + b["other_charges"] + b["cgst"] + b["sgst"] + b["igst"]))),
        ("not_exported_before", True, failing(lambda b, v: b["id"] not in exported)),
    ]
    return [{"name": n, "ok": ok and not bad, "bill_ids": bad} for n, ok, bad in checks]


@command("tally.export", ExportCreate, MONEY)
async def create_export(ctx: Ctx, p: ExportCreate) -> Done:
    org = await ctx.tx.get("orgs", ctx.principal.org_id, lock=True)
    assert org is not None
    ids = sorted(set(p.bill_ids))
    bills = await ctx.tx.find("bills", {"id__in": ids})
    if len(bills) != len(ids):
        raise not_found("Bill")
    vendors = {v["id"]: v for v in await ctx.tx.find("vendors", {
        "id__in": list({b["vendor_id"] for b in bills})})}
    earlier = await ctx.tx.find("tally_exports", {"status__in": ["QUEUED", "READY", "IMPORTED"]})
    checks = preflight(org["tally_map"], bills, vendors,
                       {i for e in earlier for i in e["bill_ids"]})
    failed = [c for c in checks if not c["ok"]]
    if failed:
        raise AppError(
            422, "TALLY_CHECKS_FAILED", "Fix these before exporting to Tally.",
            "error.tally.checks_failed",
            [{"field": c["name"], "issue": ", ".join(str(i) for i in c["bill_ids"]) or "missing"}
             for c in failed])
    row = await ctx.tx.insert("tally_exports", bill_ids=ids, checks=checks,
                              created_by=ctx.principal.user_id)
    await ctx.record("tally_export", row["id"], {"bill_ids": ids, "status": "QUEUED"},
                     event="tally.export")
    return Done(_view(row), 201)


def _view(row: Row) -> Row:
    return {k: v for k, v in row.items() if k != "xml"}


def voucher(bill: Row, lines: Sequence[Row], vendor_ledger: str, m: Row) -> Row:
    """A purchase voucher whose debits and credits sum to zero."""
    ledgers: dict[str, Any] = {}
    for line in lines:
        name = m.get("material_ledgers", {}).get(str(line["material_id"]), m["purchase_ledger"])
        ledgers[name] = ledgers.get(name, ZERO) + line["amount"]
    if bill["other_charges"]:
        ledgers[m["purchase_ledger"]] = (
            ledgers.get(m["purchase_ledger"], ZERO) + bill["other_charges"])
    for tax in ("cgst", "sgst", "igst"):
        if bill[tax]:
            name = m[f"input_{tax}_ledger"]
            ledgers[name] = ledgers.get(name, ZERO) + bill[tax]
    difference = bill["total"] - sum(ledgers.values(), ZERO)
    if difference:
        ledgers[m["round_off_ledger"]] = difference
    return {"remote_id": f"nirmaanops-{bill['id']}", "date": bill["invoice_date"],
            "number": bill["invoice_no"], "party": vendor_ledger, "total": bill["total"],
            "debits": ledgers}


async def build_export(ctx: Ctx, export_id: UUID) -> None:
    """Build the XML once. Running it again after success does nothing."""
    export = await ctx.tx.get("tally_exports", export_id, lock=True)
    if export is None or export["status"] != "QUEUED":
        return
    org = await ctx.tx.get("orgs", ctx.principal.org_id)
    assert org is not None
    m, vouchers = org["tally_map"], []
    for bill in await ctx.tx.find("bills", {"id__in": export["bill_ids"]}, order="invoice_date"):
        lines = await ctx.tx.find("bill_lines", {"bill_id": bill["id"]})
        vouchers.append(voucher(bill, lines, m["vendor_ledgers"][str(bill["vendor_id"])], m))
    xml = ctx.services.tally.build(m["company_name"], vouchers)
    after = await ctx.tx.update("tally_exports", export_id, status="READY", xml=xml)
    await ctx.record("tally_export", export_id, {"status": after["status"]}, event="tally.ready")


@command("tally.record_result", ExportResult, MONEY)
async def record_result(ctx: Ctx, p: ExportResult) -> Done:
    before = await ctx.ref("tally_exports", p.export_id, lock=True)
    if before["status"] not in ("READY", "FAILED"):
        raise conflict("EXPORT_NOT_READY", "This export is not waiting for a Tally result.")
    after = await ctx.tx.update("tally_exports", p.export_id, result=p.result,
                                status="IMPORTED" if p.result["ok"] else "FAILED")
    await ctx.record("tally_export", p.export_id, _view(after), before=_view(before))
    return Done(_view(after))


@query(MONEY)
async def tally_exports(ctx: Ctx, page: PageParams) -> Page:
    found = await ctx.page("tally_exports", {}, page)
    return Page([_view(r) for r in found.items], found.next_cursor)


@query(MONEY)
async def tally_export(ctx: Ctx, export_id: UUID) -> Row:
    return _view(await ctx.ref("tally_exports", export_id))


async def export_file(ctx: Ctx, export_id: UUID) -> bytes:
    row = await ctx.ref("tally_exports", export_id)
    if row["xml"] is None:
        raise conflict("EXPORT_NOT_READY", "The file is still being prepared.")
    return bytes(row["xml"])


async def download(app: Application, principal: Principal, export_id: UUID) -> bytes:
    if principal.role not in MONEY:
        raise forbidden()
    async with app.services.db.tenant(principal.org_id) as tx:
        now = app.clock()
        return await export_file(Ctx(tx, principal, app.services, now, now), export_id)
