"""Five facts that must always hold. Checked live by ``GET /health/invariants`` and nightly."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.application.command_router import query
from app.application.context import Ctx
from app.application.ports import Row
from app.application.principal import MANAGERS, SYSTEM
from app.domain.common import ZERO

DELTAS = ("book_delta", "verified_delta", "in_transit_delta")
FIELDS = ("book", "verified", "in_transit")


async def _ledger_matches_balances(ctx: Ctx) -> list[Row]:
    """1. Every balance equals the sum of its ledger rows."""
    zero = (ZERO,) * 3
    sums = {(r["site_id"], r["material_id"]): tuple(r[d] for d in DELTAS)
            for r in await ctx.tx.totals("stock_ledger", DELTAS, by=["site_id", "material_id"])}
    kept = {(r["site_id"], r["material_id"]): tuple(r[f] for f in FIELDS)
            for r in await ctx.tx.find("stock_balances")}
    return [{"site_id": k[0], "material_id": k[1], "ledger": sums.get(k, zero),
             "balance": kept.get(k, zero)}
            for k in sorted(sums.keys() | kept.keys()) if sums.get(k, zero) != kept.get(k, zero)]


async def _stock_is_possible(ctx: Ctx) -> list[Row]:
    """2. Nothing is negative, and no more is verified than is on the books."""
    return [{"site_id": r["site_id"], "material_id": r["material_id"]}
            for r in await ctx.tx.find("stock_balances")
            if min(r[f] for f in FIELDS) < 0 or r["verified"] > r["book"]]


async def _transit_matches_transfers(ctx: Ctx) -> list[Row]:
    """3. Stock in transit equals what open transfers have not delivered."""
    open_: dict[Any, Decimal] = {}
    for t in await ctx.tx.find("transfers", {"status__ne": "RECEIVED"}):
        key = (t["to_site_id"], t["material_id"])
        open_[key] = open_.get(key, ZERO) + t["qty"] - t["received_qty"]
    kept = {(r["site_id"], r["material_id"]): r["in_transit"]
            for r in await ctx.tx.find("stock_balances")}
    return [{"site_id": k[0], "material_id": k[1], "transfers": open_.get(k, ZERO),
             "balance": kept.get(k, ZERO)}
            for k in sorted(open_.keys() | kept.keys()) if open_.get(k, ZERO) != kept.get(k, ZERO)]


async def _approvals_are_separated(ctx: Ctx) -> list[Row]:
    """4. Each approved bill has one matching payment due, and was approved by someone else
    unless the single-owner exception was recorded."""
    due: dict[Any, list[Decimal]] = {}
    for o in await ctx.tx.find("payment_obligations", {"type": "VENDOR_BILL"}):
        due.setdefault(o["ref_id"], []).append(o["amount"])
    return [{"bill_id": b["id"]} for b in await ctx.tx.find("bills", {"status": "APPROVED"})
            if due.get(b["id"]) != [b["total"]]
            or (b["decided_by"] == b["created_by"] and not b["sod_override"])]


async def _orders_match_receipts(ctx: Ctx) -> list[Row]:
    """5. What an order shows as received equals its receipts."""
    receipts = {r["id"]: r["po_id"]
                for r in await ctx.tx.find("receipts", {"po_id__isnull": False})}
    got: dict[Any, Decimal] = {}
    for x in await ctx.tx.find("receipt_lines", {"receipt_id__in": list(receipts)}):
        key = (receipts[x["receipt_id"]], x["material_id"])
        got[key] = got.get(key, ZERO) + x["qty"]
    kept = {(r["po_id"], r["material_id"]): r["received_qty"] for r in await ctx.tx.totals(
        "po_lines", ["received_qty"], by=["po_id", "material_id"])}
    # Goods received that were never on the order are flagged as a signal, not counted here.
    return [{"po_id": k[0], "material_id": k[1], "receipts": got.get(k, ZERO), "order": v}
            for k, v in sorted(kept.items()) if got.get(k, ZERO) != v]


CHECKS = {
    "ledger_matches_balances": _ledger_matches_balances,
    "stock_is_possible": _stock_is_possible,
    "transit_matches_transfers": _transit_matches_transfers,
    "approvals_are_separated": _approvals_are_separated,
    "orders_match_receipts": _orders_match_receipts,
}


@query(MANAGERS | {"ACCOUNTANT", SYSTEM})
async def check_invariants(ctx: Ctx) -> Row:
    results = []
    for name, check in CHECKS.items():
        problems = await check(ctx)
        results.append({"name": name, "ok": not problems, "problem_count": len(problems),
                        "problems": problems[:20] if ctx.principal.org_wide else []})
    return {"ok": all(r["ok"] for r in results), "checked_at": ctx.now, "invariants": results}
