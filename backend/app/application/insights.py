"""Dashboard, morning brief, activity feed, setup guide and audit trail."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.application.command_router import query
from app.application.context import Ctx
from app.application.money import cash_flows, cash_position
from app.application.ports import Page, Row
from app.application.principal import ALL
from app.application.schemas import PageParams
from app.domain import cash
from app.domain.brief import build_brief
from app.domain.common import ZERO

OPEN_TASKS = ["PLANNED", "ACTIVE", "ON_HOLD"]


async def low_stock(ctx: Ctx, days: int = 7) -> list[Row]:
    """Materials where work starting within a week needs more than the usable stock."""
    tasks = await ctx.tx.find("tasks", {**ctx.scope(), "status": "PLANNED",
                                        "planned_start__lte": ctx.today + timedelta(days=days)})
    need: dict[tuple[UUID, str], Decimal] = {}
    for t in tasks:
        for material_id, qty in t["materials"].items():
            key = (t["site_id"], material_id)
            need[key] = need.get(key, ZERO) + Decimal(qty)
    have = {(b["site_id"], str(b["material_id"])): min(b["book"], b["verified"])
            for b in await ctx.tx.find("stock_balances", ctx.scope())}
    return [{"site_id": site, "material_id": material, "needed": qty,
             "usable": have.get((site, material), ZERO),
             "short_by": qty - have.get((site, material), ZERO)}
            for (site, material), qty in sorted(need.items(), key=str)
            if qty > have.get((site, material), ZERO)]


async def gather_facts(ctx: Ctx) -> Row:
    scope, today = ctx.scope(), ctx.today
    latest = await ctx.tx.find("attendance", {**scope, "on_date__lte": today}, order="on_date",
                               desc=True, limit=1)
    present = await ctx.tx.find("attendance", {**scope, "on_date": latest[0]["on_date"]}) if (
        latest) else []
    facts: Row = {
        "pending_actions": await ctx.tx.count("pending_actions", {
            "status": "PENDING", "expires_at__gt": ctx.now,
            **({} if ctx.principal.org_wide else {"created_by": ctx.principal.user_id})}),
        "low_stock": len(await low_stock(ctx)),
        "tasks_today": await ctx.tx.count("tasks", {
            **scope, "status__in": ["PLANNED", "ACTIVE"], "planned_start__lte": today}),
        "workers_present": len({a["worker_id"] for a in present}),
        "attendance_date": latest[0]["on_date"] if latest else None,
        "deliveries_due": await ctx.tx.count("purchase_orders", {
            **scope, "status__in": ["OPEN", "PARTIAL"], "eta": today}),
        "curing_active": await ctx.tx.count("curing_records", {**scope, "cure_until__gt": today}),
    }
    if ctx.principal.can_view_financials:
        facts["high_risk_cases"] = await ctx.tx.count("risk_cases", {
            **scope, "status": "OPEN", "priority": "HIGH"})
    if ctx.principal.org_wide:
        funding, out = await cash_flows(ctx, 30)
        runway = cash.runway(await cash_position(ctx), funding, out, today)
        facts |= {"cash": runway.opening, "cash_short_on": runway.first_shortfall_on,
                  "cash_shortfall": runway.shortfall or None}
    return facts


@query(ALL)
async def dashboard(ctx: Ctx) -> Row:
    scope = ctx.scope()
    return {
        "as_of": ctx.now, "facts": await gather_facts(ctx),
        "sites": await ctx.tx.count("sites", ctx.scope(column="id")),
        "open_tasks": await ctx.tx.count("tasks", {**scope, "status__in": OPEN_TASKS}),
        "low_stock": (await low_stock(ctx))[:20],
        "unverified_receipts": await ctx.tx.count("receipts", {**scope, "status": "UNVERIFIED"}),
        "counts_to_review": await ctx.tx.count("stock_counts", {**scope, "status": "SUBMITTED"}),
    }


@query(ALL)
async def brief_today(ctx: Ctx) -> Row:
    """Use the saved morning brief for owners; build it on the spot for everyone else."""
    user = await ctx.tx.get("users", ctx.principal.user_id) if ctx.principal.user_id else None
    language = (user or {}).get("preferences", {}).get("language", "en")
    language = "hi" if language == "hinglish" else language
    if ctx.principal.org_wide:
        saved = await ctx.tx.find("briefs", {"on_date": ctx.today, "audience": "OWNER",
                                             "language": language})
        if saved:
            return {k: saved[0][k] for k in ("on_date", "language", "text", "facts_json")}
    made = build_brief(await gather_facts(ctx), language)
    return {"on_date": ctx.today, "language": language, "text": made.text,
            "facts_json": made.facts_json}


async def save_briefs(ctx: Ctx) -> int:
    facts = await gather_facts(ctx)
    for language in ("en", "hi", "mr"):
        made = build_brief(facts, language)
        where = {"on_date": ctx.today, "audience": "OWNER", "language": language}
        await ctx.tx.delete("briefs", where)
        await ctx.tx.insert("briefs", **where, text=made.text, facts_json=made.facts_json)
    return 3


@query(ALL)
async def feed(ctx: Ctx, limit: int = 50) -> Row:
    """One list of what needs attention: drafts to confirm, checks to review, recent talks."""
    mine = {"created_by": ctx.principal.user_id}
    items: list[dict[str, Any]] = [
        {"type": "pending_action", "id": a["id"], "at": a["created_at"], "title": a["summary"],
         "command": a["command"], "expires_at": a["expires_at"]}
        for a in await ctx.tx.find("pending_actions", {
            **mine, "status": "PENDING", "expires_at__gt": ctx.now}, desc=True, limit=limit)]
    if ctx.principal.can_view_financials:
        items += [
            {"type": "risk_case", "id": c["id"], "at": c["created_at"], "title": c["summary"],
             "priority": c["priority"], "site_id": c["site_id"]}
            for c in await ctx.tx.find("risk_cases", {**ctx.scope(), "status": "OPEN"}, desc=True,
                                       limit=limit)]
    items += [
        {"type": "conversation", "id": c["id"], "at": c["last_turn_at"], "title": c["title"],
         "channel": c["channel"]}
        for c in await ctx.tx.find("conversations", mine, order="last_turn_at", desc=True,
                                   limit=limit)]
    items.sort(key=lambda i: i["at"], reverse=True)
    return {"items": items[:limit]}


@query(ALL)
async def checklist(ctx: Ctx) -> Row:
    """Setup steps, ticked from real data."""
    org = await ctx.tx.get("orgs", ctx.principal.org_id)
    steps = [
        ("add_site", await ctx.tx.count("sites") > 0),
        ("add_materials", await ctx.tx.count("materials") > 0),
        ("set_pack_sizes", await ctx.tx.count("materials", {
            "category": "CEMENT", "pack_size__isnull": True}) == 0
            and await ctx.tx.count("materials", {"category": "CEMENT"}) > 0),
        ("add_workers", await ctx.tx.count("workers") > 0),
        ("opening_stock", await ctx.tx.count("stock_ledger", {"event_type": "OPENING"}) > 0),
        ("approve_spec", await ctx.tx.count("specs", {"status": "APPROVED"}) > 0),
        ("invite_team", await ctx.tx.count("users") > 1),
    ]
    if ctx.principal.org_wide:
        steps += [("add_funding", await ctx.tx.count("funding_tranches") > 0),
                  ("map_tally", bool(org and org["tally_map"]))]
    return {"steps": [{"key": k, "done": d, "speak_key": f"guide.{k}"} for k, d in steps],
            "done": sum(d for _, d in steps), "total": len(steps)}


@query(frozenset({"OWNER", "PROJECT_MANAGER", "ACCOUNTANT"}))
async def audit_events(ctx: Ctx, page: PageParams, entity_type: str | None = None,
                       entity_id: UUID | None = None, from_date: date | None = None) -> Page:
    where = {**ctx.scope(), "entity_type": entity_type, "entity_id": entity_id}
    if from_date:
        where["occurred_at__gte"] = from_date
    return await ctx.page("change_events", where, page)
