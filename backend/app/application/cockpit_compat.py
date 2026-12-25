"""Frontend contract adapters for the cockpit shell and overview dashboard."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from app.application import insights, invariants, money
from app.application.command_router import command, query
from app.application.context import DEFAULT_ASSUMPTIONS, DEFAULT_PREFERENCES, Ctx, Done
from app.application.ports import Row
from app.application.principal import ALL, MANAGERS, MONEY, SYSTEM
from app.application.schemas import PageParams, Strict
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


_STANDARD_UNITS: tuple[dict[str, Any], ...] = (
    {"code": "bag", "label": "Bag", "base_unit": None, "factor": None},
    {"code": "kg", "label": "Kilogram", "base_unit": None, "factor": None},
    {"code": "t", "label": "Metric tonne", "base_unit": "kg", "factor": Decimal("1000")},
    {"code": "cum", "label": "Cubic metre", "base_unit": None, "factor": None},
    {"code": "m3", "label": "Cubic metre (m³)", "base_unit": None, "factor": None},
    {"code": "sqft", "label": "Square foot", "base_unit": None, "factor": None},
    {"code": "sqm", "label": "Square metre", "base_unit": None, "factor": None},
    {"code": "nos", "label": "Numbers / pieces", "base_unit": None, "factor": None},
    {"code": "l", "label": "Litre", "base_unit": None, "factor": None},
)


def _to_dec(val: Any) -> Decimal | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, Decimal):
        return val if val.is_finite() else None
    try:
        d = Decimal(str(val))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


@query(ALL)
async def ledger_view(ctx: Ctx, page: PageParams, site_id: UUID | None = None) -> Row:
    """Adapt stock_ledger page to the cockpit Page<LedgerEvent> shape."""
    found = await ctx.page("stock_ledger", ctx.scope(site_id), page)
    if not found.items:
        return {"as_of": ctx.now, "items": [], "next_cursor": None}

    sites_map = {s["id"]: s["name"] for s in await ctx.tx.find("sites", ctx.scope(column="id"))}
    materials_map = {m["id"]: m for m in await ctx.tx.find("materials", {})}
    users_map = {
        u["id"]: (u.get("full_name") or u.get("name") or "User")
        for u in await ctx.tx.find("users", {})
    }
    row_ids = [r["id"] for r in found.items]
    reversals = await ctx.tx.find("stock_ledger", {"reversal_of__in": row_ids}) if row_ids else []
    reversed_by = {str(r["reversal_of"]): str(r["id"]) for r in reversals if r.get("reversal_of")}

    items: list[dict[str, Any]] = []
    for idx, row in enumerate(found.items, start=1):
        mat = materials_map.get(row["material_id"])
        mat_name = mat["name"] if mat else "Material"
        mat_unit = mat["unit"] if mat else None
        event_label = str(row["event_type"]).replace("_", " ").capitalize()
        desc = f"{mat_name}: {row['reason']}" if row.get("reason") else f"{event_label} · {mat_name}"
        items.append({
            "id": str(row["id"]),
            "sequence": idx,
            "occurred_at": row["occurred_at"],
            "event_type": row["event_type"],
            "description": desc,
            "site_name": sites_map.get(row["site_id"]),
            "quantity": row["qty"],
            "unit": mat_unit,
            "actor": users_map.get(row["actor_id"], "System"),
            "source": row["ref_type"] or "cockpit",
            "reverses_id": str(row["reversal_of"]) if row.get("reversal_of") else None,
            "reversed_by_id": reversed_by.get(str(row["id"])),
            "version": 1,
        })
    return {"as_of": ctx.now, "items": items, "next_cursor": found.next_cursor}


@query(ALL)
async def units_list(ctx: Ctx) -> list[dict[str, Any]]:
    """Standard construction units plus any custom units used in org materials."""
    seen = {u["code"].lower() for u in _STANDARD_UNITS}
    out = [dict(u) for u in _STANDARD_UNITS]
    for mat in await ctx.tx.find("materials", {}):
        for col in ("unit", "pack_unit"):
            code = mat.get(col)
            if code and str(code).lower() not in seen:
                seen.add(str(code).lower())
                out.append({"code": str(code), "label": str(code), "base_unit": None, "factor": None})
    return out


@query(MANAGERS | {"ACCOUNTANT", SYSTEM})
async def assumptions_view(ctx: Ctx) -> Row:
    """Adapt numeric org assumptions to the cockpit AssumptionSet shape."""
    settings = await ctx.settings()
    items: list[dict[str, Any]] = []
    for key, default_raw in DEFAULT_ASSUMPTIONS.items():
        default_dec = _to_dec(default_raw)
        if default_dec is None:
            continue
        current_dec = _to_dec(settings.get(key))
        is_saved = current_dec is not None and current_dec != default_dec
        hi = max(default_dec * Decimal("3"), (current_dec or ZERO) * Decimal("2"), Decimal("10"))
        if "pct" in key.lower():
            hi = Decimal("100")
            step = Decimal("0.5")
            unit = "%"
        elif "day" in key.lower():
            step = Decimal("1")
            unit = "days"
        elif "threshold" in key.lower() or "amount" in key.lower() or "inr" in key.lower():
            step = Decimal("100") if hi >= Decimal("1000") else Decimal("1")
            unit = "INR"
        else:
            step = Decimal("1") if default_dec == int(default_dec) else Decimal("0.1")
            unit = ""
        items.append({
            "key": key,
            "label": key.replace("_", " ").capitalize(),
            "unit": unit,
            "min": ZERO,
            "max": hi,
            "step": step,
            "saved_value": current_dec if is_saved else None,
            "default_value": default_dec,
            "origin": "OWNER" if is_saved else "ASSUMED",
        })
    return {"as_of": ctx.now, "version": 1, "items": items}


@query(ALL)
async def workforce_view(ctx: Ctx) -> Row:
    scope = ctx.scope()
    sites_map = {s["id"]: s["name"] for s in await ctx.tx.find("sites", ctx.scope(column="id"))}
    workers = await ctx.tx.find("workers", scope, order="name")
    tasks_map = {t["id"]: t for t in await ctx.tx.find("tasks", scope)}

    # Compute real 7-day hours, consecutive working days, and fatigue per worker.
    week_start = ctx.today - timedelta(days=6)
    att_rows = await ctx.tx.find(
        "attendance",
        {**scope, "on_date__gte": week_start, "on_date__lte": ctx.today},
    )
    hours_by_worker: dict[Any, Decimal] = {}
    days_by_worker: dict[Any, set[Any]] = {}
    for a in att_rows:
        wid = a["worker_id"]
        h = _to_dec(a.get("hours")) or ZERO
        ot = _to_dec(a.get("ot_hours")) or ZERO
        hours_by_worker[wid] = hours_by_worker.get(wid, ZERO) + h + ot
        if a.get("on_date") is not None:
            days_by_worker.setdefault(wid, set()).add(a["on_date"])

    skill_set: set[str] = set()
    worker_rows = []
    worker_name_map: dict[Any, str] = {}
    for w in workers:
        wid = w["id"]
        worker_name_map[wid] = w["name"]
        w_skills = [str(sk).strip().lower() for sk in (w.get("skills") or []) if str(sk).strip()]
        skill_set.update(w_skills)
        worked_days = days_by_worker.get(wid, set())
        consec = 0
        cursor = ctx.today
        while cursor in worked_days:
            consec += 1
            cursor -= timedelta(days=1)
        hrs_7d = hours_by_worker.get(wid, ZERO)
        if hrs_7d >= Decimal("60") or consec >= 7:
            fatigue_state = "REST_DUE"
        elif hrs_7d >= Decimal("48") or consec >= 5:
            fatigue_state = "WATCH"
        else:
            fatigue_state = "OK"
        primary = w_skills[0] if w_skills else "general"
        worker_rows.append({
            "id": str(wid),
            "name": w["name"],
            "trade": primary.replace("_", " ").title(),
            "skill": primary,
            "skills": {sk: 5 for sk in w_skills},
            "site_id": str(w["site_id"]) if w.get("site_id") else None,
            "site_name": sites_map.get(w["site_id"]),
            "zone": w.get("zone"),
            "status": w.get("status", "ACTIVE"),
            "fatigue": fatigue_state,
            "hours_7d": hrs_7d,
            "consecutive_days": consec,
            "daily_rate": w.get("daily_rate") if ctx.principal.can_view_financials else None,
        })

    # Real active assignments with interlock summary.
    raw_assignments = await ctx.tx.find(
        "assignments",
        {**scope, "status": "ACTIVE"},
        order="on_date",
        desc=True,
        limit=100,
    )
    assignment_rows = []
    for a in raw_assignments:
        task = tasks_map.get(a.get("task_id"))
        expl = a.get("explanation") or {}
        blockers = expl.get("blockers") if isinstance(expl, dict) else None
        interlocks = (
            [
                {
                    "key": f"b-{i}",
                    "label": str(b.get("type", "Check")).replace("_", " ").title(),
                    "state": "HELD",
                    "reason": str(b.get("message") or ""),
                }
                for i, b in enumerate(blockers)
                if isinstance(b, dict)
            ]
            if isinstance(blockers, list) and blockers
            else [
                {"key": "skill", "label": "Skill match", "state": "PASS", "reason": None},
                {"key": "slot", "label": f"Shift {a.get('shift', 'FULL')}", "state": "PASS", "reason": None},
            ]
        )
        assignment_rows.append({
            "id": str(a["id"]),
            "worker_id": str(a["worker_id"]),
            "worker_name": worker_name_map.get(a["worker_id"], "Worker"),
            "task_title": task["name"] if task else "Task",
            "site_name": sites_map.get(a.get("site_id")) or "Site",
            "on_date": a["on_date"].isoformat() if a.get("on_date") else None,
            "shift": a.get("shift", "FULL"),
            "interlocks": interlocks,
            "labour_cost_inr": None,
            "labour_cost_trace_id": None,
            "net_payable_inr": None,
            "net_payable_trace_id": None,
        })

    skills = [{"id": s, "label": s.replace("_", " ").title()} for s in sorted(skill_set)]
    return {"as_of": ctx.now, "skills": skills, "workers": worker_rows, "assignments": assignment_rows}


@query(ALL)
async def stock_list_view(ctx: Ctx, site_id: UUID | None = None) -> list[dict[str, Any]]:
    scope = ctx.scope(site_id)
    sites_map = {s["id"]: s["name"] for s in await ctx.tx.find("sites", ctx.scope(column="id"))}
    mats = {m["id"]: m for m in await ctx.tx.find("materials", {})}
    balances = await ctx.tx.find("stock_balances", scope)
    rows = []
    for b in balances:
        m = mats.get(b["material_id"], {})
        rows.append({
            "id": str(b["id"]),
            "site_id": str(b["site_id"]),
            "site_name": sites_map.get(b["site_id"], "Site"),
            "material_id": str(b["material_id"]),
            "material_name": m.get("name", "Material"),
            "unit": m.get("unit", "unit"),
            "book": b["book"],
            "verified": b["verified"],
            "verified_at": b.get("created_at"),
            "in_transit": b["in_transit"],
            "as_of": ctx.now,
            "version": 1,
        })
    return rows


@query(ALL)
async def site_detail_view(ctx: Ctx, site_id: UUID) -> Row:
    site = await ctx.tx.get("sites", site_id)
    if site is None:
        return {}
    workers = await ctx.tx.find("workers", {"site_id": site_id, "status": "ACTIVE"})
    latest = await ctx.tx.find(
        "attendance", {"site_id": site_id, "on_date__lte": ctx.today},
        order="on_date", desc=True, limit=1,
    )
    present_rows = (
        await ctx.tx.find("attendance", {"site_id": site_id, "on_date": latest[0]["on_date"]})
        if latest else []
    )
    present_ids = {a["worker_id"] for a in present_rows}
    tasks_raw = await ctx.tx.find("tasks", {"site_id": site_id}, order="planned_start")
    task_rows = [
        {
            "id": str(t["id"]),
            "title": t["name"],
            "status": t["status"] if t["status"] in ("PLANNED", "ACTIVE", "BLOCKED", "DONE") else "ACTIVE",
            "progress_percent": 100 if t["status"] == "DONE" else (50 if t["status"] == "ACTIVE" else 0),
            "due_date": t["deadline"].isoformat() if t.get("deadline") else (t["planned_start"].isoformat() if t.get("planned_start") else None),
            "blocked_reason": None,
        }
        for t in tasks_raw
    ]
    stock_rows = await stock_list_view(ctx, site_id=site_id)
    cases = await ctx.tx.find("risk_cases", {"site_id": site_id, "status": "OPEN"})
    tasks_by_id = {t["id"]: t for t in tasks_raw}

    curing_raw = await ctx.tx.find("curing_records", {"site_id": site_id}, order="pour_date", desc=True)
    curing_rows = []
    for rec in curing_raw:
        pour = rec.get("pour_date")
        req_days = int(rec.get("curing_days") or 7) + int(rec.get("approved_ext_days") or 0) + int(rec.get("rain_days") or 0)
        elapsed = max(0, (ctx.today - pour).days) if pour else 0
        task_obj = tasks_by_id.get(rec.get("task_id"))
        curing_rows.append({
            "id": str(rec["id"]),
            "element": task_obj["name"] if task_obj else "Concrete pour",
            "started_at": pour.isoformat() if pour else ctx.now.isoformat(),
            "required_days": max(1, req_days),
            "elapsed_days": elapsed,
            "complete": elapsed >= req_days,
            "engineer_approved_at": None,
        })

    ev_links = await ctx.tx.find("evidence_links", {"site_id": site_id}, order="created_at", desc=True, limit=24)
    evidence_rows = [
        {
            "id": str(ev["id"]),
            "image_url": f"/api/v1/media/{ev['media_id']}/url",
            "caption": str(ev.get("entity_type") or "Site evidence").replace("_", " ").title(),
            "captured_at": ev["created_at"],
        }
        for ev in ev_links
    ]

    return {
        "id": str(site["id"]),
        "name": site["name"],
        "zone": site.get("zone"),
        "lat": site.get("lat"),
        "lng": site.get("lng"),
        "status": _site_status(cases),
        "supervisor_name": None,
        "as_of": ctx.now,
        "attendance": {
            "present": len(present_ids),
            "expected": len(workers),
            "as_of": ctx.now,
        },
        "stock": stock_rows,
        "tasks": task_rows,
        "curing": curing_rows,
        "evidence": evidence_rows,
    }


def _map_case_status(raw_status: str) -> str:
    if raw_status == "RESOLVED":
        return "APPROVED"
    if raw_status in ("OPEN", "HELD", "ASKED", "APPROVED", "REJECTED", "DISMISSED"):
        return raw_status
    return "OPEN"


@query(ALL)
async def cases_view(ctx: Ctx, page: PageParams, state: str = "active") -> Row:
    where: dict[str, Any] = {**ctx.scope()}
    if state == "active":
        where["status"] = "OPEN"
    elif state == "decided":
        where["status__ne"] = "OPEN"
    found = await ctx.page("risk_cases", where, page)
    sites_map = {s["id"]: s["name"] for s in await ctx.tx.find("sites", ctx.scope(column="id"))}
    items = [
        {
            "id": str(c["id"]),
            "ref": str(c["id"])[:8].upper(),
            "title": c["summary"],
            "site_name": sites_map.get(c["site_id"]),
            "kind": c["correlation_key"].split(":")[0] if c.get("correlation_key") else "risk",
            "status": _map_case_status(str(c["status"])),
            "severity": c["priority"] if c["priority"] in ("LOW", "MEDIUM", "HIGH") else "MEDIUM",
            "opened_at": c["created_at"],
            "updated_at": c.get("decided_at") or c["created_at"],
        }
        for c in found.items
    ]
    return {"as_of": ctx.now, "items": items, "next_cursor": found.next_cursor}


@query(ALL)
async def case_detail_view(ctx: Ctx, case_id: UUID) -> Row:
    case = await ctx.ref("risk_cases", case_id)
    signals_raw = await ctx.tx.find("risk_signals", {"case_id": case_id})
    site_name = None
    if case.get("site_id"):
        site = await ctx.tx.get("sites", case["site_id"])
        site_name = site["name"] if site else None
    users_map = {
        u["id"]: (u.get("full_name") or u.get("name") or "User")
        for u in await ctx.tx.find("users", {})
    }
    signals_out = []
    for s in signals_raw:
        facts = s.get("facts") if isinstance(s.get("facts"), dict) else {}
        obs_val = _to_dec(facts.get("observed") or facts.get("actual") or facts.get("value"))
        exp_val = _to_dec(facts.get("expected") or facts.get("baseline") or facts.get("contracted"))
        unit = str(facts.get("unit") or "COUNT")
        signals_out.append({
            "id": str(s["id"]),
            "label": str(s.get("type") or "Signal").replace("_", " ").title(),
            "observed": _metric(obs_val, unit, s.get("created_at")),
            "expected": _metric(exp_val, unit, s.get("created_at")),
            "explanation": s.get("message"),
        })
    history = []
    if case.get("decided_at"):
        history.append({
            "id": f"decision-{case['id']}",
            "at": case["decided_at"],
            "actor": users_map.get(case.get("decided_by"), "Reviewer"),
            "action": str(case["status"]),
            "reason": case.get("decision_note"),
        })
    is_open = case["status"] == "OPEN"
    return {
        "id": str(case["id"]),
        "ref": str(case["id"])[:8].upper(),
        "title": case["summary"],
        "summary": case["summary"],
        "site_name": site_name,
        "kind": case["correlation_key"].split(":")[0] if case.get("correlation_key") else "risk",
        "status": _map_case_status(str(case["status"])),
        "severity": case["priority"] if case["priority"] in ("LOW", "MEDIUM", "HIGH") else "MEDIUM",
        "opened_at": case["created_at"],
        "updated_at": case.get("decided_at") or case["created_at"],
        "version": 1,
        "signals": signals_out,
        "evidence": [],
        "allowed_actions": ["APPROVE", "REJECT", "DISMISS"] if is_open else [],
        "history": history,
    }


@query(MANAGERS | {"ACCOUNTANT", SYSTEM})
async def procurement_view(ctx: Ctx) -> Row:
    vendors = await ctx.tx.find("vendors", {}, order="name")
    mats = await ctx.tx.find("materials", {}, order="name")
    return {
        "as_of": ctx.now,
        "orders": [],
        "receipts": [],
        "bills": [],
        "compare": [],
        "vendors": [
            {
                "id": str(v["id"]),
                "name": v["name"],
                "credit_days": v.get("credit_days", 30),
                "credit_stop": bool(v.get("credit_stop")),
                "score": 40 if v.get("credit_stop") else 92,
            }
            for v in vendors
        ],
        "materials": [{"id": str(m["id"]), "name": m["name"], "unit": m["unit"]} for m in mats],
    }


@query(MONEY)
async def tally_preflight_view(ctx: Ctx) -> Row:
    inv = await invariants_report(ctx)
    all_ok = inv["passed"] == inv["total"]
    return {
        "as_of": ctx.now,
        "ready": all_ok,
        "checks": [
            {"id": i["id"], "label": i["label"], "ok": i["ok"], "detail": i["detail"]}
            for i in inv["items"]
        ],
    }


@query(MONEY)
async def tally_ledger_map_view(ctx: Ctx) -> Row:
    return {
        "as_of": ctx.now,
        "version": 1,
        "ledgers": ["Cement Purchases", "Steel Purchases", "Site Labour Wages", "GST Output Payable"],
        "rows": [
            {"key": "CEMENT", "source_label": "Cement bills", "tally_ledger": "Cement Purchases"},
            {"key": "STEEL", "source_label": "Steel bills", "tally_ledger": "Steel Purchases"},
            {"key": "PAYROLL", "source_label": "Weekly payroll", "tally_ledger": "Site Labour Wages"},
            {"key": "OUTPUT_GST", "source_label": "GST payable", "tally_ledger": "GST Output Payable"},
        ],
    }


@query(ALL)
async def voice_feed_view(ctx: Ctx, window: str = "all") -> Row:
    sites = await ctx.tx.find("sites", ctx.scope(column="id"))
    pending = await ctx.tx.count("pending_actions", {"status": "PENDING"})
    return {
        "logs_today": _metric(0, "COUNT", ctx.now),
        "sites_reporting": _metric(len(sites), "COUNT", ctx.now),
        "auto_matched": _metric(0, "COUNT", ctx.now),
        "pending_action": _metric(pending, "COUNT", ctx.now),
        "match_by_site": {
            "as_of": ctx.now,
            "rows": [{"id": str(s["id"]), "label": s["name"], "percent": 0} for s in sites],
        },
        "rows": [],
    }


@query(MANAGERS | {"ACCOUNTANT", SYSTEM})
async def audit_view(ctx: Ctx, page: PageParams) -> Row:
    found = await ctx.page("stock_ledger", ctx.scope(), page)
    users_map = {u["id"]: (u.get("full_name") or u.get("name") or "User") for u in await ctx.tx.find("users", {})}
    items = [
        {
            "id": str(r["id"]),
            "at": r["occurred_at"],
            "actor": users_map.get(r["actor_id"], "System"),
            "entity_type": "stock_ledger",
            "entity_label": str(r["event_type"]).replace("_", " ").capitalize(),
            "action": "RECORDED",
            "reason": r.get("reason"),
            "changes": [],
        }
        for r in found.items
    ]
    return {"as_of": ctx.now, "items": items, "next_cursor": found.next_cursor}
