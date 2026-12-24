"""Ripple planning: load the live plan, simulate a twist, apply the option a person picks."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field

from app.application.command_router import command, query
from app.application.context import Ctx, Done
from app.application.errors import conflict
from app.application.money import cash_flows, cash_position
from app.application.ports import Row
from app.application.principal import FINANCE, MANAGERS
from app.application.schemas import Strict
from app.domain import ripple
from app.domain.cash import COUNTED_FUNDING

RUN_TTL = timedelta(minutes=15)


class SimulateInput(Strict):
    mutations: Annotated[list[dict[str, Any]], Field(max_length=20)]
    priority_mode: Literal["deadline", "cash", "cost"] = "deadline"


class ApplyInput(Strict):
    run_id: UUID
    option: Literal["AS_IS", "REBALANCE", "HOLD"]


async def load_plan(ctx: Ctx) -> ripple.Plan:
    """The live plan, limited to open tasks. Scope is the whole organisation, because the point
    of rebalancing is to look across sites."""
    sites = await ctx.tx.find("sites", {"status__ne": "CLOSED"})
    names = {str(s["id"]): s["name"] for s in sites}
    tasks = await ctx.tx.find("tasks", {"status__in": ["PLANNED", "ACTIVE", "ON_HOLD"],
                                        "site_id__in": [s["id"] for s in sites]})
    done = await ctx.tx.totals("progress_logs", [], by=["task_id", "on_date"], where={
        "task_id__in": [t["id"] for t in tasks]})
    worked: dict[UUID, int] = {}
    for d in done:
        worked[d["task_id"]] = worked.get(d["task_id"], 0) + 1
    started = {r["task"] for r in await _issued_tasks(ctx)}
    funding, out = await cash_flows(ctx, ripple.HORIZON_DAYS)
    deliveries = []
    for po in await ctx.tx.find("purchase_orders", {"status__in": ["OPEN", "PARTIAL"],
                                                    "eta__isnull": False}):
        for line in await ctx.tx.find("po_lines", {"po_id": po["id"]}):
            if line["qty"] > line["received_qty"]:
                deliveries.append(ripple.Delivery(
                    f"{po['id']}:{line['id']}", str(po["site_id"]), str(line["material_id"]),
                    line["qty"] - line["received_qty"], po["eta"], str(po["vendor_id"])))
    stock: dict[str, dict[str, Decimal]] = {}
    for b in await ctx.tx.find("stock_balances"):
        stock.setdefault(str(b["site_id"]), {})[str(b["material_id"])] = min(
            b["book"], b["verified"])
    return ripple.Plan(
        today=ctx.today, sites=names,
        tasks=[ripple.Task(
            str(t["id"]), str(t["site_id"]), t["name"], max(t["planned_start"], ctx.today),
            max(t["duration_days"] - worked.get(t["id"], 0), Decimal(1)), dict(t["gang"]),
            # Material already issued to a task is no longer needed from the store.
            {} if t["id"] in started else {k: Decimal(v) for k, v in t["materials"].items()},
            list(t["equipment"]), [str(d) for d in t["depends_on"]], t["deadline"],
            t["delay_cost_per_day"], t["status"]) for t in tasks],
        workers=[ripple.Worker(str(w["id"]), w["name"], str(w["site_id"]) if w["site_id"] else None,
                               list(w["skills"]), w["daily_rate"])
                 for w in await ctx.tx.find("workers", {"status": "ACTIVE"})],
        stock=stock, deliveries=deliveries,
        tools=[ripple.Tool(str(e["id"]), str(e["site_id"]), e["type"], e["available"])
               for e in await ctx.tx.find("site_equipment")],
        cash_opening=await cash_position(ctx),
        cash_items=[ripple.CashItem(str(f.id), "Funding", f.amount, f.on) for f in funding
                    if f.status in COUNTED_FUNDING]
        # Future wages are left out: the simulation pays crews itself, day by day.
        + [ripple.CashItem(str(o.id), o.label, -o.amount, o.due_on) for o in out
           if not str(o.id).startswith("wages:")],
        material_names={str(m["id"]): m["name"] for m in await ctx.tx.find("materials")},
        closed={str(s["id"]): [[ctx.today, date.max]] for s in sites if s["status"] == "PAUSED"},
    )


async def _issued_tasks(ctx: Ctx) -> list[Row]:
    rows = await ctx.tx.find("stock_ledger", {"event_type": "ISSUE"})
    undone = {r["reversal_of"] for r in await ctx.tx.find("stock_ledger",
                                                          {"event_type": "REVERSAL"})}
    return [{"task": t} for r in rows if r["event_id"] not in undone for t in r["task_ids"]]


@command("ripple.simulate", SimulateInput, FINANCE)
async def simulate(ctx: Ctx, p: SimulateInput) -> Done:
    result = ripple.run(await load_plan(ctx), p.mutations, p.priority_mode)
    run = await ctx.tx.insert(
        "ripple_runs", snapshot_hash=result["snapshot_hash"], mutations=p.mutations,
        result=result, expires_at=ctx.now + RUN_TTL, created_by=ctx.principal.user_id)
    await ctx.record("ripple_run", run["id"], {"mutations": p.mutations,
                                               "recommended": result["recommended"]})
    return Done(run, 201)


@command("ripple.apply", ApplyInput, MANAGERS)
async def apply_option(ctx: Ctx, p: ApplyInput) -> Done:
    """Save the chosen option, if the plan it was based on is still the live plan.

    Dates and holds change directly. Moving stock or people involves someone on site, so those
    become suggestions that a person confirms.
    """
    run = await ctx.ref("ripple_runs", p.run_id, lock=True)
    if run["status"] != "OPEN":
        raise conflict("ALREADY_APPLIED", "This plan was already used.")
    if run["expires_at"] <= ctx.now:
        raise conflict("PLAN_EXPIRED", "This plan is over 15 minutes old. Please run it again.")
    await ctx.tx.get("orgs", ctx.principal.org_id, lock=True)  # one plan change at a time
    if ripple.snapshot_hash(await load_plan(ctx)) != run["snapshot_hash"]:
        raise conflict("PLAN_CHANGED", "Things changed since this plan. Please run it again.")
    option = next(o for o in run["result"]["options"] if o["option"] == p.option)
    for m in run["mutations"]:
        await _save_fact(ctx, m)
    held = {a["task_id"] for a in option["actions"] if a["type"] == "hold_task"}
    for item in option["affected_tasks"]:
        await _move_task(ctx, item, item["task_id"] in held)
    suggested = []
    for action in option["actions"]:
        if action["type"] == "transfer_stock":
            material = await ctx.ref("materials", UUID(action["material_id"]))
            suggested.append(await ctx.tx.insert(
                "pending_actions", command="transfer.create", channel="ripple",
                created_by=ctx.principal.user_id, expires_at=ctx.now + timedelta(days=1),
                summary=f"Move {action['qty']} {material['unit']} of {material['name']}",
                payload={"from_site_id": action["from_site_id"], "qty": action["qty"],
                         "to_site_id": action["to_site_id"], "unit": material["unit"],
                         "material_id": action["material_id"]}))
    after = await ctx.tx.update("ripple_runs", p.run_id, status="APPLIED", chosen_option=p.option)
    body = {"run_id": p.run_id, "option": p.option, "status": after["status"],
            "tasks_changed": len(option["affected_tasks"]),
            "pending_action_ids": [s["id"] for s in suggested],
            "worker_moves": [a for a in option["actions"] if a["type"] == "move_worker"]}
    await ctx.record("ripple_run", p.run_id, body)
    return Done(body)


async def _save_fact(ctx: Ctx, m: Row) -> None:
    """Keep the parts of a twist that are facts about a record, not guesses about the future."""
    if m["type"] == "task_change":
        task = await ctx.tx.get("tasks", UUID(m["task_id"]), lock=True)
        assert task is not None
        changes: dict[str, Any] = {}
        if m.get("cancel"):
            changes["status"] = "CANCELLED"
        if m.get("deadline"):
            changes["deadline"] = date.fromisoformat(m["deadline"])
        if m.get("extra_days"):
            changes["duration_days"] = max(task["duration_days"] + Decimal(str(m["extra_days"])),
                                           Decimal(1))
        if changes:
            after = await ctx.tx.update("tasks", task["id"], **changes)
            await ctx.record("task", task["id"], after, before=task, site_id=task["site_id"])
    elif m["type"] == "resource_po" and m.get("purchase_order_id"):
        po = await ctx.tx.get("purchase_orders", UUID(m["purchase_order_id"]), lock=True)
        assert po is not None
        if m.get("cancel"):
            changes = {"status": "CANCELLED"}
        elif m.get("delay_days") and po["eta"]:
            changes = {"eta": po["eta"] + timedelta(days=int(m["delay_days"]))}
        else:
            return
        after = await ctx.tx.update("purchase_orders", po["id"], **changes)
        await ctx.record("purchase_order", po["id"], after, before=po, site_id=po["site_id"])


async def _move_task(ctx: Ctx, item: Row, hold: bool) -> None:
    before = await ctx.tx.get("tasks", UUID(item["task_id"]), lock=True)
    if before is None or before["status"] == "CANCELLED":
        return
    changes: dict[str, Any] = {"status": "ON_HOLD"} if hold else {}
    if item["finish_after"]:
        # Start late enough to finish on the simulated date.
        finish = date.fromisoformat(item["finish_after"])
        start = finish - timedelta(days=max(int(before["duration_days"]) - 1, 0))
        if start > before["planned_start"] and before["status"] == "PLANNED":
            changes["planned_start"] = start
    if changes:
        after = await ctx.tx.update("tasks", before["id"], **changes)
        await ctx.record("task", before["id"], after, before=before, site_id=before["site_id"])


@query(FINANCE)
async def ripple_run(ctx: Ctx, run_id: UUID) -> Row:
    run = await ctx.ref("ripple_runs", run_id)
    return {**run, "expired": run["expires_at"] <= ctx.now}


