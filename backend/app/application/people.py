"""Attendance, wages, advances, assignments and in-person handovers."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import Field, StringConstraints

from app.application.command_router import command, query
from app.application.context import Ctx, Done
from app.application.errors import AppError, conflict, invalid, not_found
from app.application.ports import Page, Row
from app.application.principal import ALL, ENGINEERS, FINANCE, MONEY, SITE, STORE
from app.application.review import raise_signal
from app.application.schemas import Hours, Money, PageParams, Shift, Strict
from app.domain import handshake as hs
from app.domain import interlock
from app.domain.common import ZERO
from app.domain.risk import correlation_key
from app.domain.workforce import check_skill_counts, fatigue, wage

DAY_SHARE = {"FULL": Decimal(1), "AM": Decimal("0.5"), "PM": Decimal("0.5")}


class AttendanceLine(Strict):
    worker_id: UUID
    shift: Shift = "FULL"
    hours: Hours = Field(default="8", validate_default=True)  # type: ignore
    ot_hours: Hours = Field(default="0", validate_default=True)  # type: ignore


class AttendanceMark(Strict):
    site_id: UUID
    on_date: date | None = None
    entries: Annotated[list[AttendanceLine], Field(min_length=1, max_length=500)]
    # Optional cross-check: the skill counts the supervisor called out must match the total.
    by_skill: dict[str, Annotated[int, Field(ge=0)]] | None = None


class AdvanceCreate(Strict):
    worker_id: UUID
    amount: Annotated[Money, Field(gt=0)]
    given_on: date


class PayrollClose(Strict):
    from_date: date
    to_date: date
    due_on: date


class AssignmentCreate(Strict):
    task_id: UUID
    worker_ids: Annotated[list[UUID], Field(min_length=1, max_length=200)]
    on_date: date
    shift: Shift = "FULL"


class AssignmentRef(Strict):
    assignment_id: UUID


class HandshakeCreate(Strict):
    purpose: Literal["TRANSFER", "PO_DELIVERY"]
    ref_id: UUID


class HandshakeVerify(Strict):
    handshake_id: UUID
    code: Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]


# ---- attendance

@command("attendance.mark", AttendanceMark, SITE, draftable=True)
async def mark_attendance(ctx: Ctx, p: AttendanceMark) -> Done:
    """Set attendance for a site and day. Sending the same worker and shift again corrects it."""
    await ctx.ref("sites", p.site_id)
    on_date = p.on_date or ctx.today
    if on_date > ctx.today:
        raise invalid("on_date", "is in the future")
    if await ctx.tx.count("payroll_runs", {"from_date__lte": on_date, "to_date__gte": on_date}):
        raise conflict("PERIOD_CLOSED", "Wages for this day are already closed.")
    if p.by_skill is not None:
        check_skill_counts(len(p.entries), p.by_skill)
    rows = []
    # Fixed order, so two people marking the same gang cannot deadlock.
    for entry in sorted(p.entries, key=lambda e: e.worker_id):
        worker = await ctx.tx.get("workers", entry.worker_id, lock=True)
        if worker is None or not (
            worker["site_id"] is None or ctx.principal.can_access_site(worker["site_id"])
            or await ctx.tx.count("assignments", {
                "worker_id": entry.worker_id, "site_id": p.site_id, "on_date": on_date,
                "status": "ACTIVE"})
        ):
            raise not_found("Worker")
        same_day = await ctx.tx.find("attendance", {"worker_id": worker["id"], "on_date": on_date})
        mine = next((r for r in same_day if r["shift"] == entry.shift), None)
        for other in same_day:
            if other is not mine and interlock.shifts_clash(other["shift"], entry.shift):
                raise conflict("ALREADY_MARKED",
                               f"{worker['name']} is already marked for another shift.")
        if mine is not None and mine["site_id"] != p.site_id:
            raise conflict("ALREADY_MARKED", f"{worker['name']} is already marked at another site.")
        values = {"site_id": p.site_id, "hours": entry.hours, "ot_hours": entry.ot_hours}
        row = await ctx.tx.update("attendance", mine["id"], **values) if mine else (
            await ctx.tx.insert("attendance", worker_id=worker["id"], on_date=on_date,
                                shift=entry.shift, created_by=ctx.principal.user_id, **values))
        rows.append(row)
        await ctx.record("attendance", row["id"], row, before=mine, site_id=p.site_id)
        await _check_fatigue(ctx, worker, on_date, p.site_id)
    return Done({"site_id": p.site_id, "on_date": on_date, "marked": len(rows), "entries": rows},
                201)


async def _check_fatigue(ctx: Ctx, worker: Row, on_date: date, site_id: UUID) -> None:
    recent = await ctx.tx.find("attendance", {
        "worker_id": worker["id"], "on_date__gte": on_date - timedelta(days=30),
        "on_date__lte": on_date})
    today = sum((r["hours"] + r["ot_hours"] for r in recent if r["on_date"] == on_date), ZERO)
    state = fatigue({r["on_date"] for r in recent}, on_date, today)
    if state.reasons:
        await raise_signal(
            ctx, type="FATIGUE", severity="REVIEW", site_id=site_id,
            key=correlation_key(site_id, worker_id=worker["id"]),
            dedupe_key=f"fatigue:{worker['id']}:{on_date}",
            message=f"{worker['name']} needs rest. Please plan a day off.",
            facts={"worker_id": worker["id"], "on_date": on_date, "reasons": state.reasons,
                   "days_in_a_row": state.consecutive_days, "hours": state.hours},
        )


# ---- wages

async def payroll_lines(ctx: Ctx, start: date, end: date) -> list[Row]:
    rows = await ctx.tx.find("attendance", {"on_date__gte": start, "on_date__lte": end})
    multiplier = await ctx.assumption("ot_multiplier")
    worked: dict[UUID, list[Decimal]] = {}
    for r in rows:
        total = worked.setdefault(r["worker_id"], [ZERO, ZERO])
        total[0] += DAY_SHARE[r["shift"]]
        total[1] += r["ot_hours"]
    owed: dict[UUID, Decimal] = {}
    for a in await ctx.tx.find("worker_advances", {"given_on__lte": end}):
        owed[a["worker_id"]] = owed.get(a["worker_id"], ZERO) + a["amount"] - a["recovered"]
    lines = []
    for worker in await ctx.tx.find("workers", {"id__in": list(worked)}, order="name"):
        days, extra = worked[worker["id"]]
        gross = wage(days, worker["daily_rate"], extra, multiplier).labour_cost
        pay = wage(days, worker["daily_rate"], extra, multiplier,
                   min(owed.get(worker["id"], ZERO), gross))
        lines.append({
            "worker_id": worker["id"], "name": worker["name"], "days": days, "ot_hours": extra,
            "daily_rate": worker["daily_rate"], "labour_cost": pay.labour_cost,
            "advance_recovery": pay.advance_recovery, "net_payable": pay.net_payable,
            "formula_trace_json": pay.formula_trace_json,
        })
    return lines


def _sum(lines: list[Row], key: str) -> Decimal:
    return sum((x[key] for x in lines), ZERO)


@query(FINANCE)
async def payroll_summary(ctx: Ctx, from_date: date, to_date: date) -> Row:
    if to_date < from_date or (to_date - from_date).days > 92:
        raise invalid("to_date", "must be within 92 days after from_date")
    if not ctx.principal.org_wide:
        raise AppError(403, "FORBIDDEN", "Your role does not allow this action.",
                       "error.auth.forbidden")
    lines = await payroll_lines(ctx, from_date, to_date)
    return {"from_date": from_date, "to_date": to_date, "lines": lines,
            "labour_cost": _sum(lines, "labour_cost"),
            "advance_recovery": _sum(lines, "advance_recovery"),
            "net_payable": _sum(lines, "net_payable")}


@command("advance.create", AdvanceCreate, MONEY)
async def create_advance(ctx: Ctx, p: AdvanceCreate) -> Done:
    await ctx.ref("workers", p.worker_id)
    row = await ctx.tx.insert("worker_advances", worker_id=p.worker_id, amount=p.amount,
                              given_on=p.given_on, created_by=ctx.principal.user_id)
    await ctx.record("worker_advance", row["id"], row)
    return Done(row, 201)


@command("payroll.close", PayrollClose, MONEY)
async def close_payroll(ctx: Ctx, p: PayrollClose) -> Done:
    """Fix the wages for a period, recover advances and add the payment to the cash plan."""
    if p.to_date < p.from_date or p.to_date > ctx.today:
        raise invalid("to_date", "must be from from_date up to today")
    await ctx.tx.get("orgs", ctx.principal.org_id, lock=True)  # one close at a time
    if await ctx.tx.count("payroll_runs", {"from_date__lte": p.to_date,
                                           "to_date__gte": p.from_date}):
        raise conflict("PERIOD_CLOSED", "Part of this period is already closed.")
    lines = await payroll_lines(ctx, p.from_date, p.to_date)
    if not lines:
        raise conflict("NOTHING_TO_PAY", "There is no attendance in this period.")
    for line in lines:
        left = line["advance_recovery"]
        for a in await ctx.tx.find("worker_advances", {"worker_id": line["worker_id"]},
                                   order="given_on", lock=True):
            take = min(left, a["amount"] - a["recovered"])
            if take > 0:
                await ctx.tx.update("worker_advances", a["id"], recovered=a["recovered"] + take)
                left -= take
    run = await ctx.tx.insert(
        "payroll_runs", from_date=p.from_date, to_date=p.to_date, lines=lines,
        labour_cost=_sum(lines, "labour_cost"), net_payable=_sum(lines, "net_payable"),
        created_by=ctx.principal.user_id,
    )
    await ctx.tx.insert(
        "payment_obligations", type="PAYROLL", label=f"Wages {p.from_date} to {p.to_date}",
        amount=run["net_payable"], due_on=p.due_on, ref_type="payroll_run", ref_id=run["id"],
    )
    await ctx.record("payroll_run", run["id"], run, event="payroll.close")
    return Done(run, 201)


# ---- assignments

async def _candidates(ctx: Ctx, on: date, only: list[UUID] | None = None) -> list[
    interlock.Candidate]:
    where: dict[str, Any] = {"status": "ACTIVE"}
    if only is not None:
        where["id__in"] = only
    workers = await ctx.tx.find("workers", where)
    booked: dict[UUID, set[str]] = {}
    for a in await ctx.tx.find("assignments", {"on_date": on, "status": "ACTIVE"}):
        booked.setdefault(a["worker_id"], set()).add(a["shift"])
    return [interlock.Candidate(
        w["id"], w["name"], frozenset(w["skills"]),
        interlock.Place(w["lat"], w["lng"], w["zone"]), frozenset(booked.get(w["id"], ())),
    ) for w in workers]


async def _request(ctx: Ctx, task: Row, on: date, shift: str) -> interlock.Request:
    site = await ctx.ref("sites", task["site_id"])
    needs = []
    for material_id, qty in task["materials"].items():
        material = await ctx.ref("materials", UUID(material_id))
        stock = await ctx.tx.find("stock_balances", {"site_id": site["id"],
                                                     "material_id": material["id"]})
        eta, coming = None, ZERO
        for po in await ctx.tx.find("purchase_orders", {
            "site_id": site["id"], "status__in": ["OPEN", "PARTIAL"], "eta__isnull": False,
        }, order="eta"):
            for line in await ctx.tx.find("po_lines", {"po_id": po["id"],
                                                       "material_id": material["id"]}):
                left = line["qty"] - line["received_qty"]
                if left > 0 and (eta is None or po["eta"] <= on):
                    eta, coming = po["eta"], coming + left
        needs.append(interlock.MaterialNeed(
            material["id"], material["name"], Decimal(qty), stock[0]["book"] if stock else ZERO,
            stock[0]["verified"] if stock else ZERO, coming, eta))
    tools = []
    if task["equipment"]:
        have = {e["type"]: e["available"] for e in await ctx.tx.find(
            "site_equipment", {"site_id": site["id"]})}
        busy = await ctx.tx.find("assignments", {
            "site_id": site["id"], "on_date": on, "status": "ACTIVE", "task_id__ne": task["id"]})
        rivals = await ctx.tx.find("tasks", {"id__in": list({
            a["task_id"] for a in busy if interlock.shifts_clash(a["shift"], shift)})})
        tools = [interlock.EquipmentNeed(kind, have.get(kind, 0),
                                         sum(kind in t["equipment"] for t in rivals))
                 for kind in sorted(set(task["equipment"]))]
    return interlock.Request(
        on, shift, task["gang"], interlock.Place(site["lat"], site["lng"], site["zone"]),
        await ctx.assumption("max_travel_km"), await ctx.assumption("road_factor"), needs, tools)


@query(ENGINEERS | {"SUPERVISOR"})
async def recommend(ctx: Ctx, task_id: UUID, on_date: date, shift: str) -> Row:
    task = await ctx.ref("tasks", task_id)
    decision = interlock.decide(await _request(ctx, task, on_date, shift),
                                await _candidates(ctx, on_date))
    return {"task_id": task_id, "on_date": on_date, "shift": shift, "feasible": decision.feasible,
            "worker_ids": decision.selected, "blockers": decision.blockers,
            "assignment_explanation": decision.assignment_explanation}


@command("assignment.create", AssignmentCreate, ENGINEERS)
async def create_assignment(ctx: Ctx, p: AssignmentCreate) -> Done:
    """Book workers. Skill, availability and travel are checked again here, under row locks, so
    two planners cannot book the same person."""
    task = await ctx.ref("tasks", p.task_id)
    ids = sorted(set(p.worker_ids))
    for worker_id in ids:
        if await ctx.tx.get("workers", worker_id, lock=True) is None:
            raise not_found("Worker")
    decision = interlock.decide(await _request(ctx, task, p.on_date, p.shift),
                                await _candidates(ctx, p.on_date, ids))
    dropped = [e for stage in decision.assignment_explanation["funnel"]
               for e in stage["eliminated"]]
    if dropped:
        raise AppError(
            409, "WORKER_NOT_AVAILABLE", "Some workers cannot be assigned.",
            "error.assignment.worker_not_available",
            [{"field": e["name"], "issue": e["reason"]} for e in dropped])
    supply = [b for b in decision.blockers if b["check"] != "people"]
    if supply:
        raise AppError(
            409, "SUPPLY_NOT_READY", "Material or equipment is not ready for this work.",
            "error.assignment.supply_not_ready",
            [{"field": b.get("name") or b["type"], "issue": f"short by {b['short_by']}"}
             for b in supply])
    rows = []
    for worker_id in ids:
        row = await ctx.tx.insert(
            "assignments", worker_id=worker_id, task_id=p.task_id, site_id=task["site_id"],
            on_date=p.on_date, shift=p.shift, explanation=decision.assignment_explanation,
            created_by=ctx.principal.user_id)
        await ctx.record("assignment", row["id"], row, site_id=task["site_id"])
        rows.append({k: v for k, v in row.items() if k != "explanation"})
    return Done({"assignments": rows,
                 "assignment_explanation": decision.assignment_explanation}, 201)


@command("assignment.cancel", AssignmentRef, ENGINEERS)
async def cancel_assignment(ctx: Ctx, p: AssignmentRef) -> Done:
    before = await ctx.ref("assignments", p.assignment_id, lock=True)
    if before["status"] != "ACTIVE":
        raise conflict("ALREADY_CANCELLED", "This assignment is already cancelled.")
    after = await ctx.tx.update("assignments", p.assignment_id, status="CANCELLED")
    await ctx.record("assignment", p.assignment_id, after, before=before,
                     site_id=before["site_id"])
    return Done(after)


# ---- handovers

def _show_otp(ctx: Ctx, body: Any) -> Any:
    otp = ctx.services.codes.otp(UUID(body["id"]))
    return {**body, "otp": otp, "qr_payload": f"nmh1.{body['id']}.{otp}"}


@command("handshake.create", HandshakeCreate, STORE, finish=_show_otp)
async def create_handshake(ctx: Ctx, p: HandshakeCreate) -> Done:
    """The person handing over shows the code; the person receiving enters it."""
    if p.purpose == "TRANSFER":
        transfer = await ctx.ref("transfers", p.ref_id)
        await ctx.ref("sites", transfer["from_site_id"])
        site_id = transfer["to_site_id"]
    else:
        site_id = (await ctx.ref("purchase_orders", p.ref_id))["site_id"]
    id = uuid4()
    row = await ctx.tx.insert(
        "handshakes", id=id, purpose=p.purpose, ref_id=p.ref_id, site_id=site_id,
        code_hash=ctx.services.codes.digest(f"{id}:{ctx.services.codes.otp(id)}"),
        expires_at=ctx.now + hs.TTL, created_by=ctx.principal.user_id)
    body = {k: row[k] for k in ("id", "purpose", "ref_id", "site_id", "status", "expires_at")}
    await ctx.record("handshake", id, body, site_id=site_id)
    return Done(body, 201)


@command("handshake.verify", HandshakeVerify, STORE)
async def verify_handshake(ctx: Ctx, p: HandshakeVerify) -> Done:
    before = await ctx.ref("handshakes", p.handshake_id, lock=True)
    if before["created_by"] == ctx.principal.user_id:
        raise conflict("SAME_PERSON", "Someone else must enter this code.")
    state = hs.Handshake(before["code_hash"], before["expires_at"], before["attempts"],
                         before["status"])
    new, result = hs.verify(state, ctx.services.codes.digest(f"{p.handshake_id}:{p.code}"), ctx.now)
    values: dict[str, Any] = {"status": new.status, "attempts": new.attempts}
    if result == "OK":
        values |= {"verified_by": ctx.principal.user_id, "verified_at": ctx.now}
    row = await ctx.tx.update("handshakes", p.handshake_id, **values)
    keys = ("id", "purpose", "ref_id", "site_id", "status", "attempts")
    body = {k: row[k] for k in keys}
    if result != "ALREADY_USED":
        await ctx.record("handshake", p.handshake_id, body,
                         before={k: before[k] for k in keys}, site_id=before["site_id"])
    errors = {
        "WRONG_CODE": f"Wrong code. {hs.MAX_ATTEMPTS - new.attempts} tries left.",
        "EXPIRED": "This code has expired. Ask for a new one.",
        "BLOCKED": "Too many wrong tries. Ask for a new code.",
        "ALREADY_USED": "This code was already used.",
    }
    # The attempt is saved even though the caller gets an error.
    return Done(body, error=conflict(f"HANDSHAKE_{result}", errors[result])
                if result in errors else None)


# ---- reads

@query(ALL)
async def attendance(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                     on_date: date | None = None) -> Page:
    return await ctx.page("attendance", {**ctx.scope(site_id), "on_date": on_date}, page)


@query(ALL)
async def assignments(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                      on_date: date | None = None) -> Page:
    return await ctx.page("assignments", {**ctx.scope(site_id), "on_date": on_date}, page)


@query(ALL)
async def handshake_status(ctx: Ctx, handshake_id: UUID) -> Row:
    row = await ctx.tx.get("handshakes", handshake_id)
    if row and row["created_by"] == ctx.principal.user_id:
        return row  # the sender may not have access to the receiving site
    return await ctx.ref("handshakes", handshake_id)
