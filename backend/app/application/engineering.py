"""Progress, specs, cement variance and curing."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from app.application.command_router import command, query
from app.application.context import Ctx, Done
from app.application.errors import conflict, invalid, not_found
from app.application.ports import Page, Row
from app.application.principal import ALL, ENGINEERS, SITE
from app.application.review import raise_signal
from app.application.schemas import DecimalStr, Name, PageParams, Percent, Qty, Strict, Text, Unit
from app.domain import engineering as eng
from app.domain.common import ZERO
from app.domain.curing import curing
from app.domain.risk import correlation_key
from app.domain.workforce import check_skill_counts, productivity


class ProgressCreate(Strict):
    site_id: UUID
    task_id: UUID | None = None
    on_date: date | None = None
    qty: Qty | None = None
    unit: Unit | None = None
    headcount: Annotated[int, Field(ge=0, le=5000)] | None = None
    by_skill: dict[str, Annotated[int, Field(ge=0)]] = {}
    person_hours: Annotated[DecimalStr, Field(ge=0, decimal_places=2, max_digits=10)] | None = None
    note: Text | None = None
    task_done: bool = False


class SpecCreate(Strict):
    scope_type: Literal["ORG", "PROJECT", "SITE", "TASK"]
    scope_id: UUID | None = None  # not needed for ORG
    grade: Name
    cement_kg_per_m3: Annotated[DecimalStr, Field(gt=0, le=1000, decimal_places=2)]
    wastage_min_pct: Percent | None = None
    wastage_max_pct: Percent | None = None
    curing_days: Annotated[int, Field(ge=1, le=90)] = 7


class SpecRef(Strict):
    spec_id: UUID


class PourCreate(Strict):
    task_id: UUID
    pour_date: date


class CuringExtend(Strict):
    curing_id: UUID
    extra_days: Annotated[int, Field(ge=1, le=60)]
    reason: Text


class CuringRain(Strict):
    curing_id: UUID
    rain_days: Annotated[int, Field(ge=0, le=60)]


@command("progress.create", ProgressCreate, SITE, draftable=True)
async def create_progress(ctx: Ctx, p: ProgressCreate) -> Done:
    await ctx.ref("sites", p.site_id)
    task = await ctx.ref("tasks", p.task_id, lock=True) if p.task_id else None
    if task and task["site_id"] != p.site_id:
        raise invalid("task_id", "is at a different site")
    if p.by_skill:
        check_skill_counts(p.headcount if p.headcount is not None else 0, p.by_skill)
    on_date = p.on_date or ctx.today
    if on_date > ctx.today:
        raise invalid("on_date", "is in the future")
    log = await ctx.tx.insert(
        "progress_logs", site_id=p.site_id, task_id=p.task_id, on_date=on_date, qty=p.qty,
        unit=p.unit, headcount=p.headcount, by_skill=p.by_skill, person_hours=p.person_hours,
        note=p.note, created_by=ctx.principal.user_id,
    )
    if task:
        status = "DONE" if p.task_done else "ACTIVE" if task["status"] == "PLANNED" else None
        if status:
            await ctx.tx.update("tasks", task["id"], status=status)
    await ctx.record("progress_log", log["id"], log, site_id=p.site_id)
    return Done(log, 201)


@command("spec.create", SpecCreate, ENGINEERS)
async def create_spec(ctx: Ctx, p: SpecCreate) -> Done:
    if p.scope_type == "ORG":
        scope_id = ctx.principal.org_id
    elif p.scope_id is None:
        raise invalid("scope_id", f"is needed for a {p.scope_type.lower()} spec")
    else:
        table = {"PROJECT": "projects", "SITE": "sites", "TASK": "tasks"}[p.scope_type]
        scope_id = (await ctx.ref(table, p.scope_id))["id"]
    settings = await ctx.settings()
    low = p.wastage_min_pct if p.wastage_min_pct is not None else Decimal(
        settings["wastage_min_pct"])
    high = p.wastage_max_pct if p.wastage_max_pct is not None else Decimal(
        settings["wastage_max_pct"])
    if low > high:
        raise invalid("wastage_min_pct", "must not be greater than wastage_max_pct")
    where = {"scope_type": p.scope_type, "scope_id": scope_id, "grade": p.grade}
    earlier = await ctx.tx.find("specs", where, order="version", desc=True, limit=1)
    spec = await ctx.tx.insert(
        "specs", **where, version=earlier[0]["version"] + 1 if earlier else 1,
        cement_kg_per_m3=p.cement_kg_per_m3, wastage_min_pct=low, wastage_max_pct=high,
        curing_days=p.curing_days, created_by=ctx.principal.user_id,
    )
    await ctx.record("spec", spec["id"], spec)
    return Done(spec, 201)


@command("spec.approve", SpecRef, ENGINEERS)
async def approve_spec(ctx: Ctx, p: SpecRef) -> Done:
    before = await ctx.ref("specs", p.spec_id, lock=True)
    if before["status"] != "DRAFT":
        raise conflict("ALREADY_DECIDED", "This spec was already decided.")
    for old in await ctx.tx.find("specs", {
        "scope_type": before["scope_type"], "scope_id": before["scope_id"],
        "grade": before["grade"], "status": "APPROVED",
    }, lock=True):
        await ctx.tx.update("specs", old["id"], status="SUPERSEDED")
    after = await ctx.tx.update("specs", p.spec_id, status="APPROVED",
                                approved_by=ctx.principal.user_id, approved_at=ctx.now)
    await ctx.record("spec", p.spec_id, after, before=before)
    return Done(after)


def _spec(row: Row) -> eng.Spec:
    return eng.Spec(row["id"], row["scope_type"], row["scope_id"], row["grade"], row["version"],
                    row["status"], row["cement_kg_per_m3"], row["wastage_min_pct"],
                    row["wastage_max_pct"], row["curing_days"])


async def spec_for(ctx: Ctx, task: Row) -> eng.Spec:
    site = await ctx.tx.get("sites", task["site_id"])
    assert site is not None
    scopes = {"TASK": task["id"], "SITE": site["id"], "PROJECT": site["project_id"],
              "ORG": ctx.principal.org_id}
    ids = [*scopes.values()]
    rows = await ctx.tx.find("specs", {"scope_id__in": ids})
    if task["spec_id"] and all(r["id"] != task["spec_id"] for r in rows):
        rows += await ctx.tx.find("specs", {"id": task["spec_id"]})
    return eng.choose_spec([_spec(r) for r in rows], scopes, task["spec_id"])


async def _tasks_sharing_issues(ctx: Ctx, task_id: UUID, cement: list[UUID]) -> tuple[
    set[UUID], list[Row]]:
    """Follow shared issues until no new task turns up, so their total is compared once."""
    group, rows, todo = {task_id}, {}, {task_id}
    while todo:
        found = await ctx.tx.find("stock_ledger", {
            "task_ids__overlap": list(todo), "material_id__in": cement})
        rows.update({r["id"]: r for r in found})
        todo = {t for r in found for t in r["task_ids"]} - group
        group |= todo
    return group, list(rows.values())


async def task_variance(ctx: Ctx, task_id: UUID) -> Row:
    await ctx.ref("tasks", task_id)
    cement = [m["id"] for m in await ctx.tx.find("materials", {"category": "CEMENT"})]
    group, rows = await _tasks_sharing_issues(ctx, task_id, cement)
    # Issues lower the book, returns and reversals raise it, so the negated sum is net use.
    used = -sum((r["book_delta"] for r in rows), ZERO)
    tasks = [await ctx.ref("tasks", t) for t in sorted(group)]
    expected = []
    for task in tasks:
        if task["area_sqft"] is None or task["thickness_mm"] is None:
            raise conflict("MEASUREMENT_MISSING",
                           f"Add the area and thickness for {task['name']} first.")
        expected.append(eng.expected_cement(
            eng.Slab(task["area_sqft"], task["thickness_mm"], task["beam_allowance_pct"]),
            await spec_for(ctx, task),
        ))
    total = eng.combine(expected)
    found = eng.compare(total, used)
    return {
        "task_ids": [t["id"] for t in tasks], "site_id": tasks[0]["site_id"],
        "volume_m3": total.volume_m3, "expected_kg": total.cement_kg, "expected_bags": total.bags,
        "band_low_kg": total.band_low_kg, "band_high_kg": total.band_high_kg,
        "actual_kg": found.actual_kg, "status": found.status, "note": found.note,
        "difference_kg": found.difference_kg, "difference_pct": found.difference_pct,
        "formula_trace_json": {"expected": total.formula_trace_json,
                               "variance": found.formula_trace_json},
    }


async def check_task(ctx: Ctx, task_id: UUID) -> None:
    """Raise a signal when finished work used more or less cement than expected."""
    task = await ctx.ref("tasks", task_id)
    if task["area_sqft"] is None or task["thickness_mm"] is None:
        return
    result = await task_variance(ctx, task_id)
    others = await ctx.tx.find("tasks", {"id__in": result["task_ids"]})
    # Work in progress always looks low, so wait until every task in the group is done.
    if result["status"] == "WITHIN_EXPECTED" or any(t["status"] != "DONE" for t in others):
        return
    first = min(result["task_ids"])
    await raise_signal(
        ctx, type="CEMENT_VARIANCE", severity="REVIEW", site_id=task["site_id"],
        key=correlation_key(task["site_id"], task_id=first),
        dedupe_key=f"cement:{first}:{result['actual_kg']}", message=result["note"], facts=result,
    )


async def check_productivity(ctx: Ctx, task_id: UUID) -> None:
    task = await ctx.ref("tasks", task_id)
    logs = [x for x in await ctx.tx.find("progress_logs", {"task_id": task_id})
            if x["qty"] and x["person_hours"]]
    if not logs or not task["baseline_hours_per_unit"]:
        return
    found = productivity(
        sum((x["person_hours"] for x in logs), ZERO), sum((x["qty"] for x in logs), ZERO),
        task["baseline_hours_per_unit"], min(x["headcount"] or 0 for x in logs),
    )
    if found and found.flagged:
        await raise_signal(
            ctx, type="PRODUCTIVITY", severity="INFO", site_id=task["site_id"],
            key=correlation_key(task["site_id"], task_id=task_id),
            dedupe_key=f"productivity:{task_id}",
            message="This task is taking longer than its norm. Check for waiting time or rework.",
            facts={"hours_per_unit": found.hours_per_unit, "above_pct": found.above_baseline_pct,
                   "formula_trace_json": found.formula_trace_json},
        )


# ---- curing

@command("curing.start", PourCreate, SITE, draftable=True)
async def start_curing(ctx: Ctx, p: PourCreate) -> Done:
    task = await ctx.ref("tasks", p.task_id)
    if p.pour_date > ctx.today:
        raise invalid("pour_date", "is in the future")
    spec = await spec_for(ctx, task)
    # The version used is pinned, so approving a new spec later does not move this date.
    row = await ctx.tx.insert(
        "curing_records", site_id=task["site_id"], task_id=task["id"], spec_id=spec.id,
        pour_date=p.pour_date, curing_days=spec.curing_days, created_by=ctx.principal.user_id,
        cure_until=curing(p.pour_date, spec.curing_days, ctx.today).cure_until,
    )
    await ctx.record("curing", row["id"], row, site_id=task["site_id"])
    return Done(_curing_view(ctx, row), 201)


async def _change_curing(ctx: Ctx, id: UUID, reason: str | None = None, **changes: int) -> Done:
    before = await ctx.ref("curing_records", id, lock=True)
    new = {**before, **changes}
    until = curing(new["pour_date"], new["curing_days"], ctx.today,
                   new["approved_ext_days"], new["rain_days"]).cure_until
    after = await ctx.tx.update("curing_records", id, cure_until=until, **changes)
    await ctx.record("curing", id, {**after, "reason": reason}, before=before,
                     site_id=before["site_id"])
    return Done(_curing_view(ctx, after))


@command("curing.extend", CuringExtend, ENGINEERS)
async def extend_curing(ctx: Ctx, p: CuringExtend) -> Done:
    row = await ctx.ref("curing_records", p.curing_id, lock=True)
    return await _change_curing(ctx, p.curing_id, p.reason,
                                approved_ext_days=row["approved_ext_days"] + p.extra_days)


@command("curing.log_rain", CuringRain, SITE, draftable=True)
async def log_rain(ctx: Ctx, p: CuringRain) -> Done:
    return await _change_curing(ctx, p.curing_id, rain_days=p.rain_days)


def _curing_view(ctx: Ctx, row: Row) -> Row:
    state = curing(row["pour_date"], row["curing_days"], ctx.today, row["approved_ext_days"],
                   row["rain_days"])
    return {**row, "complete": state.complete, "days_left": state.days_left,
            "message": state.message, "formula_trace_json": state.formula_trace_json}


@query(ALL)
async def curing_list(ctx: Ctx, page: PageParams, site_id: UUID | None = None) -> Page:
    found = await ctx.page("curing_records", ctx.scope(site_id), page)
    return Page([_curing_view(ctx, r) for r in found.items], found.next_cursor)


@query(ALL)
async def progress_logs(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                        task_id: UUID | None = None) -> Page:
    return await ctx.page("progress_logs", {**ctx.scope(site_id), "task_id": task_id}, page)


@query(ALL)
async def specs(ctx: Ctx, page: PageParams, status: str | None = None) -> Page:
    return await ctx.page("specs", {"status": status}, page)


@query(ENGINEERS)
async def variance(ctx: Ctx, task_id: UUID) -> Row:
    if await ctx.tx.get("tasks", task_id) is None:
        raise not_found("Task")
    return await task_variance(ctx, task_id)
