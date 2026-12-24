"""Frontend contract adapters for the cockpit shell and overview dashboard."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

from app.application import insights, invariants, money
from app.application.command_router import command, query
from app.application.context import DEFAULT_PREFERENCES, Ctx, Done
from app.application.ports import Row
from app.application.principal import ALL, MANAGERS, MONEY, SYSTEM
from app.application.schemas import Strict
from app.domain import cash
from app.domain.common import ZERO


class EmptyBody(Strict):
    pass


def _metric(value: int | Decimal | None, unit: str, as_of: Any) -> dict[str, Any]:
    return {"value": value, "unit": unit, "as_of": as_of, "trace_id": None}


def _site_status(open_cases: list[Row]) -> str:
    if any(c["priority"] == "HIGH" for c in open_cases):
        return "ACTION"
    if open_cases:
        return "WATCH"
    return "OK"


@query(ALL)
async def overview(ctx: Ctx) -> Row:
    """Adapt dashboard facts and live records to the cockpit Overview shape."""
    scope = ctx.scope()
    facts = await insights.gather_facts(ctx)
    sites = await ctx.tx.find("sites", ctx.scope(column="id"))
    workers = await ctx.tx.find("workers", {**scope, "status": "ACTIVE"})
    cases = await ctx.tx.find("risk_cases", {**scope, "status": "OPEN"})
    cases_by_site: dict[Any, list[Row]] = {}
    for c in cases:
        if c["site_id"] is not None:
            cases_by_site.setdefault(c["site_id"], []).append(c)

    latest_att = await ctx.tx.find(
        "attendance", {**scope, "on_date__lte": ctx.today}, order="on_date", desc=True, limit=1
    )
    present_rows = (
        await ctx.tx.find("attendance", {**scope, "on_date": latest_att[0]["on_date"]})
        if latest_att
        else []
    )
    present_by_site: dict[Any, set[Any]] = {}
    for a in present_rows:
        present_by_site.setdefault(a["site_id"], set()).add(a["worker_id"])

    workers_by_site: dict[Any, int] = {}
    for w in workers:
        if w["site_id"] is not None:
            workers_by_site[w["site_id"]] = workers_by_site.get(w["site_id"], 0) + 1

    site_pins = [
        {
            "id": str(s["id"]),
            "name": s["name"],
            "zone": s["zone"],
            "lat": s["lat"],
            "lng": s["lng"],
            "status": _site_status(cases_by_site.get(s["id"], [])),
        }
        for s in sites
    ]
    capacity_rows = [
        {
            "id": str(s["id"]),
            "label": s["name"],
            "percent": (
                round(100 * len(present_by_site.get(s["id"], set())) / workers_by_site[s["id"]])
                if workers_by_site.get(s["id"], 0) > 0
                else 0
            ),
        }
        for s in sites
    ]

    safe_val: Decimal | None = None
    deficit: dict[str, Any] | None = None
    if ctx.principal.can_view_financials:
        funding, out = await money.cash_flows(ctx, 14)
        runway = cash.runway(await money.cash_position(ctx), funding, out, ctx.today, 14)
        safe_val = runway.opening
        if runway.first_shortfall_on is not None:
            deficit = {
                "date": runway.first_shortfall_on.isoformat(),
                "shortfall_inr": runway.shortfall,
                "as_of": ctx.now,
                "trace_id": None,
            }

    return {
        "workers": _metric(len(workers), "COUNT", ctx.now),
        "sites": _metric(len(sites), "COUNT", ctx.now),
        "safe_to_spend": _metric(safe_val, "INR", ctx.now),
        "active_gangs": _metric(int(facts["workers_present"]), "COUNT", ctx.now),
        "pending_logs": _metric(int(facts["pending_actions"]), "COUNT", ctx.now),
        "site_pins": site_pins,
        "capacity": {"as_of": ctx.now, "rows": capacity_rows},
        "deficit": deficit,
        "ripple_note": None,
    }


@query(MONEY)
async def cash_runway_view(ctx: Ctx, days: int = 14) -> Row:
    """Adapt cash.runway() output to the cockpit CashRunway shape."""
    span = max(1, min(days, 90))
    funding, out = await money.cash_flows(ctx, span)
    opening = await money.cash_position(ctx)
    result = cash.runway(opening, funding, out, ctx.today, span)

    by_day = {r["date"]: r for r in result.days}
    balance = opening
    points = []
    for offset in range(span + 1):
        day = ctx.today + timedelta(days=offset)
        entry = by_day.get(day)
        inflow = Decimal(str(entry["in"])) if entry else ZERO
        outflow = Decimal(str(entry["out"])) if entry else ZERO
        if entry:
            balance = Decimal(str(entry["balance"]))
        points.append({
            "date": day.isoformat(),
            "projected_inr": balance,
            "inflow_inr": inflow,
            "outflow_inr": outflow,
        })

    wage_flows = sorted(
        (o for o in out if str(o.id).startswith("wages:")),
        key=lambda o: o.due_on,
    )
    next_wage = wage_flows[0] if wage_flows else None

    tranches = await ctx.tx.find(
        "funding_tranches", {}, order="expected_on", desc=True, limit=50
    )
    movements = [
        {
            "id": str(f["id"]),
            "party": f["kind"],
            "amount_inr": f["amount"],
            "date": (f["received_on"] or f["expected_on"]).isoformat()
            if (f["received_on"] or f["expected_on"])
            else None,
            "status": f["status"],
        }
        for f in tranches
    ]

    return {
        "as_of": ctx.now,
        "points": points,
        "verified": _metric(opening, "INR", ctx.now),
        "expected": _metric(result.expected_not_counted, "INR", ctx.now),
        "first_deficit_date": result.first_shortfall_on.isoformat()
        if result.first_shortfall_on
        else None,
        "next_payroll_label": next_wage.label if next_wage else None,
        "next_payroll_date": next_wage.due_on.isoformat() if next_wage else None,
        "next_payroll": _metric(next_wage.amount if next_wage else None, "INR", ctx.now),
        "movements": movements,
        "trace_id": None,
    }


@query(MONEY)
async def obligations_view(ctx: Ctx, window: str = "all") -> Row:
    """Adapt open payment obligations and ranking scores to ObligationList."""
    rows = await ctx.tx.find("payment_obligations", {"status": "OPEN"}, order="due_on", desc=False)
    ranked = await money.obligation_ranking(ctx)
    meta = {str(item["id"]): item for item in ranked["items"]}

    horizon = {"daily": 1, "weekly": 7, "monthly": 30}.get(window)
    cutoff = ctx.today + timedelta(days=horizon) if horizon is not None else None

    items = []
    for o in rows:
        due = o["due_on"]
        if cutoff is not None and (due is None or due > cutoff):
            continue
        info = meta.get(str(o["id"]), {})
        credit_stop = bool(info.get("credit_stop"))
        blocked_tasks = int(info.get("blocked_tasks", 0))
        blocked_sites = int(info.get("blocked_sites", 0))
        if credit_stop or o["type"] == "PAYROLL":
            blast = "CRITICAL"
        elif blocked_sites >= 2 or blocked_tasks >= 2:
            blast = "HIGH"
        elif blocked_tasks == 1 or o["type"] == "OUTPUT_GST":
            blast = "MEDIUM"
        else:
            blast = "LOW"
        if credit_stop:
            interlock, reason = "LOCKED", "Vendor is on credit stop"
        elif o["type"] == "VENDOR_BILL" and o["ref_id"] is None:
            interlock, reason = "REVIEW", "No linked bill record"
        else:
            interlock, reason = "PASS", None
        items.append({
            "id": str(o["id"]),
            "party": o["label"],
            "voucher_ref": o["ref_type"],
            "amount_inr": o["amount"] - o["paid_amount"],
            "due_date": due.isoformat() if due else None,
            "blast_radius": blast,
            "blast_note": f"{blocked_tasks} task(s) waiting" if blocked_tasks > 0 else None,
            "do_not_defer": bool(o["type"] == "PAYROLL" or credit_stop),
            "interlock_state": interlock,
            "interlock_reason": reason,
        })

    return {"as_of": ctx.now, "items": items}


async def _collect_notices(ctx: Ctx) -> list[dict[str, Any]]:
    scope = ctx.scope()
    pending_where: dict[str, Any] = {
        "status": "PENDING",
        "expires_at__gt": ctx.now,
    }
    if not ctx.principal.org_wide:
        pending_where["created_by"] = ctx.principal.user_id
    pending = await ctx.tx.find("pending_actions", pending_where, order="created_at", desc=True, limit=30)
    notices: list[dict[str, Any]] = [
        {
            "id": str(p["id"]),
            "title": p["summary"],
            "body": p["command"],
            "href": "/cockpit",
            "created_at": p["created_at"],
        }
        for p in pending
    ]
    if ctx.principal.can_view_financials:
        cases = await ctx.tx.find(
            "risk_cases", {**scope, "status": "OPEN"}, order="created_at", desc=True, limit=30
        )
        notices.extend(
            {
                "id": str(c["id"]),
                "title": c["summary"],
                "body": f"Priority: {c['priority']}",
                "href": f"/cockpit/cases/{c['id']}",
                "created_at": c["created_at"],
            }
            for c in cases
        )
    notices.sort(key=lambda n: n["created_at"], reverse=True)
    return notices[:50]


@query(ALL)
async def notifications(ctx: Ctx) -> list[dict[str, Any]]:
    """Build real notifications from pending actions and open risk cases."""
    user = await ctx.tx.get("users", ctx.principal.user_id) if ctx.principal.user_id else None
    read_ids = set((user or {}).get("preferences", {}).get("read_notice_ids", []))
    return [{**n, "read": n["id"] in read_ids} for n in await _collect_notices(ctx)]


@command("notifications.read_all", EmptyBody, ALL)
async def mark_all_notifications_read(ctx: Ctx, _p: EmptyBody) -> Done:
    assert ctx.principal.user_id is not None
    user = await ctx.tx.get("users", ctx.principal.user_id, lock=True)
    assert user is not None
    notices = await _collect_notices(ctx)
    existing = list(user["preferences"].get("read_notice_ids", []))
    merged = list(dict.fromkeys([*(n["id"] for n in notices), *existing]))[:100]
    prefs = {**DEFAULT_PREFERENCES, **user["preferences"], "read_notice_ids": merged}
    await ctx.tx.update("users", user["id"], preferences=prefs)
    return Done({"ok": True, "marked": len(notices)})


@query(MANAGERS | {"ACCOUNTANT", SYSTEM})
async def invariants_report(ctx: Ctx) -> Row:
    """Adapt check_invariants() output to the cockpit InvariantReport shape."""
    raw = await invariants.check_invariants(ctx)
    rows = raw["invariants"]
    items = [
        {
            "id": r["name"],
            "name": r["name"].replace("_", " ").capitalize(),
            "label": r["name"].replace("_", " ").capitalize(),
            "ok": bool(r["ok"]),
            "detail": None if r["ok"] else f"{r['problem_count']} issue(s) found",
        }
        for r in rows
    ]
    return {
        "passed": sum(1 for r in items if r["ok"]),
        "total": len(items),
        "as_of": raw["checked_at"],
        "items": items,
    }
