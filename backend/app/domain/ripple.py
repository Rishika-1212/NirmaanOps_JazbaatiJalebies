"""What-if planning. A twist changes a copy of the plan; three responses are then simulated.

Everything here works on in-memory copies. Nothing is saved until a person picks an option.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.domain.common import ZERO, DomainError, dec, plain, q
from app.domain.workforce import STANDARD_HOURS

HORIZON_DAYS = 45
MAX_TASKS = 200
OPTIONS = ("AS_IS", "REBALANCE", "HOLD")
PRIORITY_MODES = ("deadline", "cash", "cost")
MIN_GANG_SHARE = Decimal("0.5")  # below half a gang, the task does not move


@dataclass(slots=True)
class Task:
    id: str
    site_id: str
    name: str
    start: date
    work_days: Decimal
    gang: dict[str, int] = field(default_factory=dict)
    materials: dict[str, Decimal] = field(default_factory=dict)
    equipment: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    deadline: date | None = None
    delay_cost_per_day: Decimal = ZERO
    status: str = "PLANNED"


@dataclass(slots=True)
class Worker:
    id: str
    name: str
    site_id: str | None
    skills: list[str]
    daily_rate: Decimal
    away: list[list[date]] = field(default_factory=list)  # inclusive [from, to] pairs


@dataclass(slots=True)
class Delivery:
    id: str
    site_id: str
    material_id: str
    qty: Decimal
    eta: date
    vendor_id: str | None = None
    cost: Decimal = ZERO


@dataclass(slots=True)
class Tool:
    id: str
    site_id: str
    type: str
    count: int
    down: list[list[date]] = field(default_factory=list)


@dataclass(slots=True)
class CashItem:
    id: str
    label: str
    amount: Decimal  # positive in, negative out
    on: date


@dataclass(slots=True)
class Plan:
    today: date
    sites: dict[str, str]  # id -> name
    tasks: list[Task]
    workers: list[Worker]
    stock: dict[str, dict[str, Decimal]]  # site -> material -> usable
    deliveries: list[Delivery]
    tools: list[Tool]
    cash_opening: Decimal
    cash_items: list[CashItem]
    material_names: dict[str, str] = field(default_factory=dict)
    closed: dict[str, list[list[date]]] = field(default_factory=dict)  # site -> closed periods
    policy: dict[str, Any] = field(default_factory=dict)


def snapshot_hash(plan: Plan) -> str:
    """Changes whenever any fact behind the plan changes, so a stale option cannot be applied."""
    payload = {
        "today": plan.today.isoformat(),
        "sites": plan.sites,
        "tasks": [
            {
                "id": t.id, "site_id": t.site_id, "name": t.name, "start": t.start.isoformat(),
                "work_days": format(t.work_days, "f"), "gang": t.gang,
                "materials": {k: format(v, "f") for k, v in t.materials.items()},
                "equipment": t.equipment, "depends_on": t.depends_on,
                "deadline": t.deadline.isoformat() if t.deadline else None,
                "delay_cost_per_day": format(t.delay_cost_per_day, "f"), "status": t.status,
            }
            for t in plan.tasks
        ],
        "workers": [
            {
                "id": w.id, "name": w.name, "site_id": w.site_id, "skills": w.skills,
                "daily_rate": format(w.daily_rate, "f"),
                "away": [[d.isoformat() for d in p] for p in w.away],
            }
            for w in plan.workers
        ],
        "stock": {s: {m: format(v, "f") for m, v in sh.items()} for s, sh in plan.stock.items()},
        "deliveries": [
            {
                "id": d.id, "site_id": d.site_id, "material_id": d.material_id,
                "qty": format(d.qty, "f"), "eta": d.eta.isoformat(),
                "vendor_id": d.vendor_id, "cost": format(d.cost, "f"),
            }
            for d in plan.deliveries
        ],
        "tools": [
            {
                "id": tl.id, "site_id": tl.site_id, "type": tl.type, "count": tl.count,
                "down": [[d.isoformat() for d in p] for p in tl.down],
            }
            for tl in plan.tools
        ],
        "cash_opening": format(plan.cash_opening, "f"),
        "cash_items": [
            {"id": c.id, "label": c.label, "amount": format(c.amount, "f"), "on": c.on.isoformat()}
            for c in plan.cash_items
        ],
        "material_names": plan.material_names,
        "closed": {s: [[d.isoformat() for d in p] for p in ps] for s, ps in plan.closed.items()},
        "policy": plain(plan.policy),
    }
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


# ------------------------------------------------------------------ mutations

def _date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _period(plan: Plan, m: dict[str, Any]) -> list[date]:
    start = _date(m.get("from_date") or plan.today)
    end = _date(m.get("to_date") or start)
    if end < start:
        raise DomainError("INVALID_PERIOD", "The end date is before the start date.")
    return [start, end]


def _pick(items: Sequence[Any], wanted: Any, what: str) -> Any:
    for item in items:
        if item.id == str(wanted):
            return item
    raise DomainError("UNKNOWN_REFERENCE", f"That {what} is not in the current plan.",
                      id=str(wanted))


def _site(plan: Plan, value: Any) -> str:
    if str(value) not in plan.sites:
        raise DomainError("UNKNOWN_REFERENCE", "That site is not in the current plan.",
                          id=str(value))
    return str(value)


def site_status(plan: Plan, m: dict[str, Any]) -> None:
    """Close a site for a period: rain, inspection, strike, access blocked."""
    plan.closed.setdefault(_site(plan, m["site_id"]), []).append(_period(plan, m))


def worker_availability(plan: Plan, m: dict[str, Any]) -> None:
    """Named workers, or a number of people with a skill, are away for a period."""
    period = _period(plan, m)
    if m.get("worker_ids"):
        for worker_id in m["worker_ids"]:
            _pick(plan.workers, worker_id, "worker").away.append(period)
        return
    pool = [
        w for w in plan.workers
        if (not m.get("skill") or m["skill"] in w.skills)
        and (not m.get("site_id") or w.site_id == str(m["site_id"]))
        and not any(a <= period[0] and period[1] <= b for a, b in w.away)
    ]
    for worker in sorted(pool, key=lambda w: w.id)[: int(m.get("count") or len(pool))]:
        worker.away.append(period)


def task_change(plan: Plan, m: dict[str, Any]) -> None:
    """Move, extend, cancel or re-prioritise a task, or change its need for a material."""
    task = _pick(plan.tasks, m["task_id"], "task")
    if m.get("cancel"):
        task.status = "CANCELLED"
    if m.get("start"):
        task.start = _date(m["start"])
    if m.get("extra_days"):
        task.work_days = max(task.work_days + dec(m["extra_days"]), Decimal(1))
    if m.get("deadline"):
        task.deadline = _date(m["deadline"])
    for material, qty in (m.get("materials") or {}).items():
        task.materials[str(material)] = dec(qty)


def resource_po(plan: Plan, m: dict[str, Any]) -> None:
    """A delivery is delayed, cut short or cancelled, or stock is found to be missing."""
    if m.get("purchase_order_id"):
        rows = [d for d in plan.deliveries if d.id.split(":")[0] == str(m["purchase_order_id"])]
        if not rows:
            raise DomainError("UNKNOWN_REFERENCE", "That order is not in the current plan.")
        for row in rows:
            if m.get("cancel"):
                plan.deliveries.remove(row)
                continue
            if m.get("delay_days"):
                row.eta += timedelta(days=int(m["delay_days"]))
            if m.get("qty") is not None:
                row.qty = dec(m["qty"])
        return
    site, material = _site(plan, m["site_id"]), str(m["material_id"])
    shelf = plan.stock.setdefault(site, {})
    shelf[material] = max(shelf.get(material, ZERO) + dec(m["stock_change"]), ZERO)


def equipment(plan: Plan, m: dict[str, Any]) -> None:
    """Equipment of one type at a site is out of use for a period."""
    period, site = _period(plan, m), _site(plan, m["site_id"])
    rows = [t for t in plan.tools if t.site_id == site and t.type == m["type"]]
    if not rows:
        raise DomainError("UNKNOWN_REFERENCE", "That equipment is not at this site.",
                          type=m["type"])
    rows[0].down.append(period)


def funding_expense(plan: Plan, m: dict[str, Any]) -> None:
    """Money moves: a payment slips, a new cost appears, or a receipt changes."""
    if m.get("cash_item_id"):
        item = _pick(plan.cash_items, m["cash_item_id"], "payment")
        if m.get("cancel"):
            plan.cash_items.remove(item)
            return
        if m.get("delay_days"):
            item.on += timedelta(days=int(m["delay_days"]))
        if m.get("amount") is not None:
            item.amount = dec(m["amount"])
        return
    plan.cash_items.append(CashItem(
        f"new:{len(plan.cash_items)}", str(m.get("label") or "New item"), dec(m["amount"]),
        _date(m.get("on") or plan.today),
    ))


def policy_constraint(plan: Plan, m: dict[str, Any]) -> None:
    """A rule limits the plan: shorter days, a cap on people per site, or no transfers."""
    for key in ("max_hours_per_day", "max_workers_per_site"):
        if m.get(key) is not None:
            limit = dec(m[key])
            if limit <= 0:
                raise DomainError("INVALID_POLICY", "The limit must be more than zero.")
            plan.policy[key] = limit
    for key in ("no_worker_moves", "no_stock_transfers"):
        if m.get(key) is not None:
            plan.policy[key] = bool(m[key])


MUTATIONS: dict[str, Callable[[Plan, dict[str, Any]], None]] = {
    f.__name__: f for f in (
        site_status, worker_availability, task_change, resource_po, equipment, funding_expense,
        policy_constraint,
    )
}


def mutate(plan: Plan, mutations: Sequence[dict[str, Any]]) -> Plan:
    """Apply any combination of mutations, in order, to a copy."""
    changed = copy.deepcopy(plan)
    for mutation in mutations:
        body = dict(mutation)
        kind = body.pop("type", None)
        if kind == "equipment":
            body["type"] = body.pop("equipment_type", None)
        if kind not in MUTATIONS:
            raise DomainError("UNKNOWN_MUTATION", "This kind of change is not supported.",
                              type=kind)
        try:
            MUTATIONS[kind](changed, body)
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            raise DomainError("INVALID_MUTATION", "Some details of the change are missing.",
                              type=kind, problem=type(exc).__name__) from None
    return changed


# ------------------------------------------------------------------ simulation

@dataclass(slots=True)
class Outcome:
    option: str
    finish: dict[str, date | None]
    idle_reasons: dict[str, dict[str, int]]
    labour_cost: Decimal
    delay_cost: Decimal
    late_days: int
    lowest_cash: Decimal
    cash_short_on: date | None
    actions: list[dict[str, Any]]


def _within(day: date, periods: Sequence[Sequence[date]]) -> bool:
    return any(a <= day <= b for a, b in periods)


def simulate(plan: Plan, option: str) -> Outcome:
    """Run the plan one day at a time for a fixed horizon.

    * ``AS_IS``: each site works with only its own people and stock.
    * ``REBALANCE``: idle people and spare stock may move to a site that is short.
    * ``HOLD``: a task that cannot start fully supplied waits, and its crew is not paid to stand by.
    """
    # Shallow copy only the mutable stock shelves; never mutate the caller's Plan.
    stock: dict[str, dict[str, Decimal]] = {site: dict(shelf) for site, shelf in plan.stock.items()}
    tasks = [t for t in plan.tasks if t.status not in ("DONE", "CANCELLED")]
    if len(tasks) > MAX_TASKS:
        raise DomainError("PLAN_TOO_LARGE", "Too many open tasks to simulate at once.")
    open_ids = {t.id for t in tasks}
    left = {t.id: t.work_days for t in tasks}
    finish: dict[str, date | None] = {t.id: None for t in tasks}
    supplied: set[str] = set()
    idle: dict[str, dict[str, int]] = {t.id: {} for t in tasks}
    actions: list[dict[str, Any]] = []
    moved: set[tuple[str, str]] = set()
    cash, lowest, short_on, labour = plan.cash_opening, plan.cash_opening, None, ZERO
    can_move = option == "REBALANCE" and not plan.policy.get("no_worker_moves")
    can_ship = option == "REBALANCE" and not plan.policy.get("no_stock_transfers")
    pace = min(
        plan.policy.get("max_hours_per_day", STANDARD_HOURS) / STANDARD_HOURS, Decimal(1)
    )
    cap = plan.policy.get("max_workers_per_site")
    cap_int = int(cap) if cap is not None else None
    one = Decimal(1)
    eps = Decimal("0.0001")
    seven_days = timedelta(days=7)

    # Most urgent first, so contested people and stock go where a deadline is nearest.
    tasks.sort(key=lambda t: (t.deadline or date.max, -t.delay_cost_per_day, t.start, t.id))
    gang_totals = {t.id: sum(t.gang.values()) for t in tasks}
    gang_sorted = {t.id: tuple(sorted((sk, cnt) for sk, cnt in t.gang.items() if cnt > 0)) for t in tasks}

    # Pre-sort workers once and bucket by skill (preserving global hire order).
    workers_sorted = sorted(plan.workers, key=_hire_order)
    workers_by_skill: dict[str, list[Worker]] = {}
    for w in workers_sorted:
        for sk in w.skills:
            workers_by_skill.setdefault(sk, []).append(w)

    # Pre-index deliveries and cash items by day (past-due items collapse onto day 0).
    deliveries_by_day: dict[date, list[Delivery]] = {}
    for drop in plan.deliveries:
        key = plan.today if drop.eta < plan.today else drop.eta
        deliveries_by_day.setdefault(key, []).append(drop)

    cash_by_day: dict[date, Decimal] = {}
    for item in plan.cash_items:
        key = plan.today if item.on < plan.today else item.on
        cash_by_day[key] = cash_by_day.get(key, ZERO) + item.amount

    # Index tasks by site for fast reserved-stock lookup.
    tasks_by_site: dict[str, list[Task]] = {}
    for t in tasks:
        tasks_by_site.setdefault(t.site_id, []).append(t)

    def reserved(site: str, material: str, cutoff: date) -> Decimal:
        """Stock a site needs for its own unfinished work within the next week."""
        total = ZERO
        for t in tasks_by_site.get(site, ()):
            if t.id not in supplied and finish[t.id] is None and t.start <= cutoff:
                need = t.materials.get(material)
                if need:
                    total += need
        return total

    closed_map = plan.closed
    all_tools = plan.tools
    hold_min = one if option == "HOLD" else MIN_GANG_SHARE

    for offset in range(HORIZON_DAYS):
        day = plan.today + timedelta(days=offset)
        cutoff = day + seven_days

        drops = deliveries_by_day.get(day)
        if drops:
            for drop in drops:
                shelf = stock.setdefault(drop.site_id, {})
                shelf[drop.material_id] = shelf.get(drop.material_id, ZERO) + drop.qty
                cash -= drop.cost
        cash_delta = cash_by_day.get(day)
        if cash_delta:
            cash += cash_delta

        # Track unavailable workers for this day in O(W).
        busy: set[str] = {w.id for w in workers_sorted if w.away and _within(day, w.away)}
        on_site: dict[str, int] = {}
        tools: dict[tuple[str, str], int] = {}
        for x in all_tools:
            if not (x.down and _within(day, x.down)):
                tkey = (x.site_id, x.type)
                tools[tkey] = tools.get(tkey, 0) + x.count
        site_closed_today: dict[str, bool] = {}

        for task in tasks:
            tid = task.id
            if finish[tid] is not None or task.start > day:
                continue

            if task.depends_on and any(
                d in open_ids and (finish[d] is None or finish[d] >= day)  # type: ignore[operator]
                for d in task.depends_on
            ):
                continue

            sid = task.site_id
            sc = site_closed_today.get(sid)
            if sc is None:
                periods = closed_map.get(sid)
                sc = bool(periods and _within(day, periods))
                site_closed_today[sid] = sc
            if sc:
                idle_t = idle[tid]
                idle_t["site_closed"] = idle_t.get("site_closed", 0) + 1
                continue

            if task.equipment and any(tools.get((sid, kind), 0) < 1 for kind in task.equipment):
                idle_t = idle[tid]
                idle_t["equipment"] = idle_t.get("equipment", 0) + 1
                continue

            if tid not in supplied and task.materials:
                shelf = stock.setdefault(sid, {})
                gaps = {m: n - shelf.get(m, ZERO) for m, n in task.materials.items()
                        if n > shelf.get(m, ZERO)}
                if gaps and can_ship:
                    for material, gap in list(gaps.items()):
                        donors = sorted(
                            ((s, sh.get(material, ZERO) - reserved(s, material, cutoff))
                             for s, sh in stock.items() if s != sid),
                            key=lambda x: (-x[1], x[0]),
                        )
                        if sum((spare for _, spare in donors if spare > ZERO), ZERO) < gap:
                            continue
                        for donor, spare in donors:
                            take = min(spare, gap)
                            if take <= ZERO:
                                break
                            stock[donor][material] -= take
                            shelf[material] = shelf.get(material, ZERO) + take
                            gap -= take
                            actions.append({"type": "transfer_stock", "from_site_id": donor,
                                            "to_site_id": sid, "material_id": material,
                                            "qty": take, "on": day, "task_id": tid})
                        del gaps[material]
                if gaps:
                    idle_t = idle[tid]
                    idle_t["material"] = idle_t.get("material", 0) + 1
                    if option == "AS_IS":
                        crew, _ = _crew_fast(gang_sorted[tid], sid, workers_by_skill, busy, False)
                        pay = ZERO
                        for w, _ in crew:
                            pay += w.daily_rate
                            busy.add(w.id)
                        labour += pay
                        cash -= pay
                    continue

            crew, share = _crew_fast(gang_sorted[tid], sid, workers_by_skill, busy, can_move)
            if cap_int is not None:
                room = cap_int - on_site.get(sid, 0)
                if len(crew) > room:
                    crew = crew[: max(room, 0)]
                    total_g = gang_totals[tid]
                    share = Decimal(len(crew)) / total_g if total_g else one
            if task.gang and share < hold_min:
                idle_t = idle[tid]
                idle_t["people"] = idle_t.get("people", 0) + 1
                continue
            if tid not in supplied:
                shelf = stock.setdefault(sid, {})
                for material, need in task.materials.items():
                    shelf[material] = shelf.get(material, ZERO) - need
                supplied.add(tid)
            for kind in task.equipment:
                tools[(sid, kind)] -= 1
            pay = ZERO
            for worker, borrowed in crew:
                if borrowed and (worker.id, tid) not in moved:
                    moved.add((worker.id, tid))
                    actions.append({"type": "move_worker", "worker_id": worker.id,
                                    "name": worker.name, "from_site_id": worker.site_id,
                                    "to_site_id": sid, "on": day, "task_id": tid})
                busy.add(worker.id)
                pay += worker.daily_rate
            on_site[sid] = on_site.get(sid, 0) + len(crew)
            labour += pay
            cash -= pay
            left[tid] -= (share if task.gang else one) * pace
            if left[tid] <= eps:
                finish[tid] = day
        if cash < lowest:
            lowest = cash
        if cash < ZERO and short_on is None:
            short_on = day

    late, delay_cost = 0, ZERO
    end = plan.today + timedelta(days=HORIZON_DAYS)
    for task in tasks:
        if task.deadline is not None:
            days = max(((finish[task.id] or end) - task.deadline).days, 0)
            late += days
            delay_cost += task.delay_cost_per_day * days
    if option == "HOLD":
        actions += [
            {"type": "hold_task", "task_id": t.id, "name": t.name,
             "reason": max(idle[t.id], key=lambda r: idle[t.id][r])}
            for t in tasks if idle[t.id]
        ]
    return Outcome(option, finish, idle, labour, delay_cost, late, lowest, short_on, actions)


def _crew_fast(
    gang_spec: tuple[tuple[str, int], ...],
    site_id: str,
    workers_by_skill: dict[str, list[Worker]],
    busy: set[str],
    can_borrow: bool,
) -> tuple[list[tuple[Worker, bool]], Decimal]:
    """Pick a crew using pre-sorted skill buckets and O(1) busy-set checks."""
    crew: list[tuple[Worker, bool]] = []
    used: set[str] = set()
    share = Decimal(1)
    for skill, count in gang_spec:
        bucket = workers_by_skill.get(skill, ())
        picked = 0
        # Own site first
        for w in bucket:
            if w.site_id == site_id and w.id not in busy and w.id not in used:
                used.add(w.id)
                crew.append((w, False))
                picked += 1
                if picked == count:
                    break
        # Borrow from other sites if allowed and short
        if can_borrow and picked < count:
            for w in bucket:
                if w.site_id != site_id and w.id not in busy and w.id not in used:
                    used.add(w.id)
                    crew.append((w, True))
                    picked += 1
                    if picked == count:
                        break
        s = Decimal(picked) / count
        if s < share:
            share = s
    return crew, share


def _hire_order(worker: Worker) -> tuple[int, Decimal, str]:
    """Single-trade people first, so those with several trades stay free for scarce work."""
    return len(worker.skills), worker.daily_rate, worker.id


def _crew(
    task: Task, free: Sequence[Worker], can_borrow: bool
) -> tuple[list[tuple[Worker, bool]], Decimal]:
    """Pick a crew and return it with the share of the full gang it covers.

    The share is set by the scarcest trade: ten helpers cannot replace a missing mason.
    """
    crew: list[tuple[Worker, bool]] = []
    used: set[str] = set()
    share = Decimal(1)
    for skill, count in sorted(task.gang.items()):
        if count <= 0:
            continue
        able = [w for w in free if skill in w.skills and w.id not in used]
        own = [w for w in able if w.site_id == task.site_id]
        others = [w for w in able if w.site_id != task.site_id] if can_borrow else []
        chosen = (sorted(own, key=_hire_order) + sorted(others, key=_hire_order))[:count]
        used.update(w.id for w in chosen)
        crew += [(w, w.site_id != task.site_id) for w in chosen]
        share = min(share, Decimal(len(chosen)) / count)
    return crew, share


# ------------------------------------------------------------------ comparison

def _rank_key(mode: str) -> Callable[[Outcome], tuple[Any, ...]]:
    def key(o: Outcome) -> tuple[Any, ...]:
        cost = o.labour_cost + o.delay_cost
        order = OPTIONS.index(o.option)
        if mode == "deadline":
            return (o.late_days, cost, order)
        if mode == "cash":
            return (-o.lowest_cash, o.late_days, order)
        return (cost, o.late_days, order)
    return key


def run(plan: Plan, mutations: Sequence[dict[str, Any]], priority_mode: str) -> dict[str, Any]:
    if priority_mode not in PRIORITY_MODES:
        raise DomainError("INVALID_PRIORITY_MODE", "Choose deadline, cash or cost.")
    before = simulate(plan, "AS_IS")
    changed = mutate(plan, mutations)
    outcomes = [simulate(changed, option) for option in OPTIONS]
    best = min(outcomes, key=_rank_key(priority_mode))
    names = {t.id: t for t in changed.tasks}

    def describe(o: Outcome) -> dict[str, Any]:
        affected = [
            {"task_id": tid, "name": names[tid].name, "site_id": names[tid].site_id,
             "finish_before": before.finish.get(tid), "finish_after": done,
             "beyond_horizon": done is None, "waiting_on": o.idle_reasons[tid]}
            for tid, done in o.finish.items() if done != before.finish.get(tid)
        ]
        return {
            "option": o.option, "recommended": o is best, "affected_tasks": affected,
            "late_days": o.late_days, "labour_cost": q(o.labour_cost),
            "delay_cost": q(o.delay_cost), "total_cost": q(o.labour_cost + o.delay_cost),
            "extra_cost": q(o.labour_cost + o.delay_cost - before.labour_cost - before.delay_cost),
            "lowest_cash": q(o.lowest_cash), "cash_short_on": o.cash_short_on,
            "actions": o.actions,
        }

    return plain({
        "snapshot_hash": snapshot_hash(plan), "priority_mode": priority_mode,
        "horizon_days": HORIZON_DAYS, "recommended": best.option,
        "options": [describe(o) for o in outcomes],
    })
