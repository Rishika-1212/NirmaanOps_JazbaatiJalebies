"""Ten surprise twists an organiser might call out, run against one small but realistic plan."""

import copy
import time
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.domain.common import DomainError
from app.domain.ripple import (
    MUTATIONS,
    CashItem,
    Delivery,
    Plan,
    Task,
    Tool,
    Worker,
    mutate,
    run,
    snapshot_hash,
)

T = date(2026, 12, 24)


def day(n):
    return T + timedelta(days=n)


def plan() -> Plan:
    return Plan(
        today=T, sites={"A": "Baner", "B": "Wakad"},
        tasks=[
            Task("slab", "A", "Slab", T, D(3), {"mason": 2, "helper": 2}, {"cement": D(500)},
                 ["mixer"], [], day(4), D(10000)),
            Task("plaster", "A", "Plaster", T, D(2), {"mason": 1}, {"cement": D(100)}, [],
                 ["slab"], day(7), D(3000)),
            Task("wall", "B", "Wall", day(8), D(4), {"mason": 2, "helper": 1}, {"cement": D(200)},
                 [], [], day(15), D(2000)),
        ],
        workers=[
            Worker("m1", "Asha", "A", ["mason"], D(900)),
            Worker("m2", "Ravi", "A", ["mason"], D(900)),
            Worker("h1", "Sunil", "A", ["helper"], D(600)),
            Worker("h2", "Meena", "A", ["helper"], D(600)),
            Worker("m3", "Imran", "B", ["mason"], D(950)),
            Worker("m4", "Lata", "B", ["mason"], D(950)),
            Worker("h3", "Joy", "B", ["helper"], D(600)),
        ],
        stock={"A": {"cement": D(600)}, "B": {"cement": D(900)}},
        deliveries=[Delivery("po1:l1", "B", "cement", D(300), day(5), "v1")],
        tools=[Tool("t1", "A", "mixer", 1)],
        cash_opening=D(100000), cash_items=[CashItem("client", "Client payment", D(200000), day(6)),
                                            CashItem("rent", "Rent", D(-50000), day(3))],
    )


def twist(*mutations, mode="deadline", base=None):
    result = run(base or plan(), mutations, mode)
    assert [o["option"] for o in result["options"]] == ["AS_IS", "REBALANCE", "HOLD"]
    assert sum(o["recommended"] for o in result["options"]) == 1
    return result, {o["option"]: o for o in result["options"]}


def moved(option):
    return {t["task_id"]: t["finish_after"] for t in option["affected_tasks"]}


def test_baseline_has_no_delay():
    _, o = twist()
    assert o["AS_IS"]["late_days"] == 0 and o["AS_IS"]["affected_tasks"] == []


def test_01_two_days_of_rain_close_a_site():
    _, o = twist({"type": "site_status", "site_id": "A", "from_date": str(T),
                  "to_date": str(day(1))})
    assert moved(o["AS_IS"]) == {"slab": str(day(4)), "plaster": str(day(6))}
    assert o["AS_IS"]["affected_tasks"][0]["waiting_on"] == {"site_closed": 2}


def test_02_masons_do_not_turn_up():
    result, o = twist({"type": "worker_availability", "worker_ids": ["m1", "m2"],
                       "to_date": str(day(4))})
    assert o["AS_IS"]["late_days"] > 0 and o["REBALANCE"]["late_days"] == 0
    assert {a["worker_id"] for a in o["REBALANCE"]["actions"]} >= {"m3", "m4"}
    assert result["recommended"] == "REBALANCE"


def test_03_cement_on_site_is_found_missing():
    result, o = twist({"type": "resource_po", "site_id": "A", "material_id": "cement",
                       "stock_change": "-400"})
    assert o["AS_IS"]["affected_tasks"][0]["beyond_horizon"]
    ship = [a for a in o["REBALANCE"]["actions"] if a["type"] == "transfer_stock"]
    assert ship[0]["qty"] == "300" and o["REBALANCE"]["late_days"] == 0
    assert D(o["HOLD"]["labour_cost"]) < D(o["AS_IS"]["labour_cost"])  # nobody paid to wait
    assert result["recommended"] == "REBALANCE"


def test_04_delivery_slips_a_week():
    base = plan()
    base.stock["B"] = {}
    _, o = twist({"type": "resource_po", "purchase_order_id": "po1", "delay_days": 7}, base=base)
    assert moved(o["AS_IS"])["wall"] == str(day(15))
    with pytest.raises(DomainError):
        mutate(plan(), [{"type": "resource_po", "purchase_order_id": "nope", "cancel": True}])


def test_05_mixer_breaks_down():
    _, o = twist({"type": "equipment", "site_id": "A", "equipment_type": "mixer",
                  "to_date": str(day(2))})
    assert moved(o["REBALANCE"])["slab"] == str(day(5))
    assert o["REBALANCE"]["affected_tasks"][0]["waiting_on"] == {"equipment": 3}


def test_06_client_payment_is_late():
    _, before = twist()
    _, o = twist({"type": "funding_expense", "cash_item_id": "client", "delay_days": 30},
                 {"type": "funding_expense", "label": "Crane hire", "amount": "-45000",
                  "on": str(day(2))}, mode="cash")
    assert before["AS_IS"]["cash_short_on"] is None
    assert o["AS_IS"]["cash_short_on"] == str(day(3)) and D(o["AS_IS"]["lowest_cash"]) < 0


def test_07_client_adds_work_and_pulls_the_date_in():
    _, o = twist({"type": "task_change", "task_id": "slab", "extra_days": "2",
                  "deadline": str(day(2))})
    assert o["AS_IS"]["late_days"] == 2 and o["AS_IS"]["delay_cost"] == "20000.00"


def test_08_new_rule_caps_people_and_hours():
    _, o = twist({"type": "policy_constraint", "max_hours_per_day": "4"})
    assert moved(o["AS_IS"])["slab"] == str(day(5))
    _, o = twist({"type": "policy_constraint", "no_worker_moves": True,
                  "no_stock_transfers": True},
                 {"type": "worker_availability", "worker_ids": ["m1", "m2"],
                  "to_date": str(day(4))})
    assert o["REBALANCE"]["actions"] == []
    assert o["REBALANCE"]["late_days"] == o["AS_IS"]["late_days"]


def test_09_everything_goes_wrong_at_once():
    result, o = twist(
        {"type": "site_status", "site_id": "A"},
        {"type": "worker_availability", "skill": "mason", "site_id": "A", "count": 2,
         "to_date": str(day(6))},
        {"type": "resource_po", "site_id": "A", "material_id": "cement", "stock_change": "-300"},
        {"type": "equipment", "site_id": "A", "equipment_type": "mixer", "to_date": str(day(1))},
        {"type": "funding_expense", "cash_item_id": "client", "cancel": True},
        {"type": "task_change", "task_id": "wall", "cancel": True},
        {"type": "policy_constraint", "max_workers_per_site": 4},
    )
    assert o["REBALANCE"]["late_days"] < o["AS_IS"]["late_days"]
    assert result["recommended"] == "REBALANCE"
    assert len(MUTATIONS) == 7


def test_10_a_big_firm_still_gets_an_answer_in_half_a_second():
    base = plan()
    base.sites = {f"S{n}": f"Site {n}" for n in range(10)}
    base.tasks = [Task(f"t{n}", f"S{n % 10}", f"Task {n}", day(n % 12), D(3),
                       {"mason": 1, "helper": 2}, {"cement": D(50)}, [],
                       [f"t{n - 10}"] if n >= 10 else [], day(n % 12 + 8), D(1000))
                  for n in range(100)]
    base.workers = [Worker(f"w{n}", f"W{n}", f"S{n % 10}", ["mason" if n % 3 else "helper"],
                           D(700)) for n in range(150)]
    base.stock = {s: {"cement": D(2000)} for s in base.sites}
    base.tools, base.deliveries = [], []
    change = {"type": "site_status", "site_id": "S1", "to_date": str(day(3))}
    times = []
    for _ in range(20):
        start = time.perf_counter()
        twist(change, base=base)
        times.append(time.perf_counter() - start)
    assert sorted(times)[18] < 0.5  # p95


def test_simulation_never_changes_the_live_plan():
    live = plan()
    before, code = copy.deepcopy(live), snapshot_hash(live)
    run(live, [{"type": "site_status", "site_id": "A"}], "cost")
    assert live == before and snapshot_hash(live) == code
    live.stock["A"]["cement"] -= 1
    assert snapshot_hash(live) != code
    with pytest.raises(DomainError):
        mutate(live, [{"type": "task_change"}])
