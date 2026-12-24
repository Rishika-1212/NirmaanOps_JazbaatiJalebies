"""Repeatable stress, concurrency, latency, Tally XML, and import verification harness.

Usage:
  # Offline domain benchmarks (Ripple p50/p95, Tally XML round-trip, GSTIN validation):
  python scripts/stress_test.py

  # Full live stack concurrency tests (requires running API + seeded owner token):
  API_BASE_URL=https://your-host/api/v1 OWNER_TOKEN=... python scripts/stress_test.py --live
"""

from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import sys
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domain.common import gstin_valid
from app.domain.ripple import CashItem, Delivery, Plan, Task, Tool, Worker, run as ripple_run
from app.infrastructure.tally.xml import TallyXml


def _build_plan(num_sites: int = 3, num_workers: int = 100, num_tasks: int = 24) -> Plan:
    today = date.today()
    sites = {f"s{i}": f"Site {i + 1}" for i in range(num_sites)}
    skills_pool = [["MASON"], ["BAR_BENDER"], ["HELPER"], ["CARPENTER"], ["MASON", "HELPER"]]
    workers = [
        Worker(
            id=f"w{i}",
            name=f"Worker {i + 1}",
            site_id=f"s{i % num_sites}",
            skills=skills_pool[i % len(skills_pool)],
            daily_rate=Decimal("750") + Decimal((i % 5) * 50),
        )
        for i in range(num_workers)
    ]
    tasks = [
        Task(
            id=f"t{i}",
            site_id=f"s{i % num_sites}",
            name=f"Task {i + 1}",
            start=today + timedelta(days=i % 7),
            work_days=Decimal("4"),
            gang={"MASON": 2, "HELPER": 4, "BAR_BENDER": 1},
            materials={"cement": Decimal("40")},
            equipment=["mixer"] if i % 4 == 0 else [],
            depends_on=[f"t{i - 3}"] if i >= 3 else [],
            deadline=today + timedelta(days=10 + (i % 15)),
            delay_cost_per_day=Decimal("5000"),
        )
        for i in range(num_tasks)
    ]
    stock = {sid: {"cement": Decimal("1200")} for sid in sites}
    deliveries = [
        Delivery(
            id=f"d{i}",
            site_id=f"s{i % num_sites}",
            material_id="cement",
            qty=Decimal("200"),
            eta=today + timedelta(days=3 + i),
            cost=Decimal("76000"),
        )
        for i in range(3)
    ]
    tools = [Tool(id=f"eq{i}", site_id=f"s{i}", type="mixer", count=1) for i in range(num_sites)]
    cash_items = [
        CashItem(id="c1", label="Payroll cycle", amount=Decimal("-280000"), on=today + timedelta(days=5)),
        CashItem(id="c2", label="RA Bill inflow", amount=Decimal("650000"), on=today + timedelta(days=9)),
    ]
    return Plan(
        today=today,
        sites=sites,
        tasks=tasks,
        workers=workers,
        stock=stock,
        deliveries=deliveries,
        tools=tools,
        cash_opening=Decimal("400000"),
        cash_items=cash_items,
        material_names={"cement": "OPC 53 Cement"},
    )


def benchmark_ripple(iterations: int = 50) -> dict[str, float]:
    plan = _build_plan(num_sites=3, num_workers=100, num_tasks=24)
    mutations = [
        {"type": "site_status", "site_id": "s0", "from_date": plan.today.isoformat(), "to_date": (plan.today + timedelta(days=1)).isoformat()}
    ]
    # Warm-up once
    ripple_run(plan, mutations, "deadline")
    samples_ms: list[float] = []
    for i in range(iterations):
        mode = ("deadline", "cash", "cost")[i % 3]
        t0 = time.perf_counter()
        result = ripple_run(plan, mutations, mode)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert len(result["options"]) == 3
        samples_ms.append(elapsed_ms)
    samples_ms.sort()
    p50 = statistics.median(samples_ms)
    p95_idx = min(len(samples_ms) - 1, int(round(0.95 * (len(samples_ms) - 1))))
    p95 = samples_ms[p95_idx]
    p99 = samples_ms[-1]
    print(f"[Ripple 50x | 3 sites, 100 workers, 24 tasks] p50={p50:.2f}ms  p95={p95:.2f}ms  max={p99:.2f}ms")
    assert p95 < 500.0, f"Ripple p95 exceeded 500ms: {p95:.2f}ms"
    return {"p50_ms": round(p50, 2), "p95_ms": round(p95, 2), "max_ms": round(p99, 2)}


def verify_tally_xml() -> None:
    tally = TallyXml()
    gstin = "27AAPFU0939F1ZV"
    assert gstin_valid(gstin), f"Expected valid GSTIN: {gstin}"
    assert not gstin_valid("27AAPFU0939F1Z0"), "Bad check digit must fail GSTIN validation"
    assert not gstin_valid("27AABCU9603R1ZM"), "Bad check digit must fail GSTIN validation"
    vouchers = [
        {
            "remote_id": "bill-001",
            "date": date.today(),
            "number": "INV-2026-001",
            "party": "Vendor Ledger A",
            "total": Decimal("118000.00"),
            "debits": {
                "Cement Purchases": Decimal("100000.00"),
                "Input CGST 9%": Decimal("9000.00"),
                "Input SGST 9%": Decimal("9000.00"),
            },
        }
    ]
    xml = tally.build("Demo Construction Co", vouchers)
    # TallyXml.build automatically calls check() to parse back and confirm zero-sum balance
    parsed_ok = tally.parse_response(
        b"<RESPONSE><CREATED>1</CREATED><ALTERED>0</ALTERED><IGNORED>0</IGNORED>"
        b"<ERRORS>0</ERRORS><EXCEPTIONS>0</EXCEPTIONS></RESPONSE>"
    )
    assert parsed_ok["ok"] is True
    assert len(xml) > 200
    print(f"[Tally XML] round-trip balanced ({len(xml)} bytes), GSTIN check-digit valid")


async def live_concurrency_tests(base_url: str, token: str, pending_action_id: str | None) -> None:
    import httpx

    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=15) as client:
        # 1. Health invariants check
        inv = await client.get("/health/invariants", headers=headers)
        inv.raise_for_status()
        body = inv.json()
        checks = body.get("invariants", [])
        passed = sum(1 for c in checks if c.get("ok"))
        print(f"[Invariants] {passed}/{len(checks)} OK (overall={body.get('ok')})")
        assert body.get("ok") is True, body

        # 2. 20x parallel identical confirm race (if pending_action_id provided)
        if pending_action_id:
            idem_key = f"race-{uuid4()}"
            race_headers = {**headers, "Idempotency-Key": idem_key}
            resps = await asyncio.gather(
                *[
                    client.post(f"/pending-actions/{pending_action_id}/confirm", headers=race_headers)
                    for _ in range(20)
                ]
            )
            statuses = [r.status_code for r in resps]
            ok_2xx = sum(1 for s in statuses if 200 <= s < 300)
            print(f"[Idempotency 20x Confirm Race] statuses={statuses} (2xx={ok_2xx})")
            assert ok_2xx >= 1
            assert all(s in {200, 201, 409} for s in statuses)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--iterations", type=int, default=50)
    args = parser.parse_args()

    benchmark_ripple(args.iterations)
    verify_tally_xml()

    if args.live:
        base_url = os.environ["API_BASE_URL"]
        token = os.environ["OWNER_TOKEN"]
        pending_id = os.environ.get("PENDING_ACTION_ID")
        asyncio.run(live_concurrency_tests(base_url, token, pending_id))


if __name__ == "__main__":
    main()
