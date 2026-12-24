"""10,000 random stock movements never break the ledger."""

from decimal import Decimal

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.domain.common import ZERO, DomainError
from app.domain.inventory import Balance, EventType, apply, plan, plan_count, plan_reversal
from tests.integration.conftest import days

SITES = ("a", "b", "c")
STEPS = 100  # movements in each example; 100 examples make 10,000

quantity = st.decimals(min_value="0.001", max_value="500", places=3)
movement = st.tuples(
    st.sampled_from(list(EventType)), st.sampled_from(SITES), st.sampled_from(SITES), quantity,
    st.booleans(),
)


@settings(max_examples=100, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.lists(movement, min_size=STEPS, max_size=STEPS))
def test_ten_thousand_movements(steps):
    balances = {s: Balance() for s in SITES}
    ledger, events = [], []

    def total():
        return sum((b.book + b.in_transit for b in balances.values()), ZERO)

    for event, site, other, qty, verified in steps:
        before, was = dict(balances), total()
        try:
            if event is EventType.COUNT_ADJUSTMENT:
                moves = [plan_count(site, "m", balances[site], qty)]
            elif event is EventType.REVERSAL:
                if not events:
                    continue
                moves = plan_reversal(events.pop())
            else:
                moves = plan(event, qty, site, "m", balances[site], verified=verified,
                             to_site_id=other)
            trial = dict(balances)
            for m in moves:
                trial[m.site_id] = apply(trial[m.site_id], m)
        except DomainError:
            assert balances == before  # a refused entry changes nothing
            continue
        balances = trial
        ledger += moves
        if event not in (EventType.REVERSAL, EventType.COUNT_ADJUSTMENT):
            events.append(moves)
        if event in (EventType.TRANSFER_DISPATCH, EventType.TRANSFER_RECEIPT,
                     EventType.RECEIPT_VERIFIED):
            assert total() == was  # moving or checking stock neither makes nor loses any

        for name, balance in balances.items():
            assert min(balance.book, balance.verified, balance.in_transit) >= 0
            assert balance.verified <= balance.book
            mine = [m for m in ledger if m.site_id == name]
            assert balance == Balance(
                sum((m.book_delta for m in mine), ZERO),
                sum((m.verified_delta for m in mine), ZERO),
                sum((m.in_transit_delta for m in mine), ZERO))


def test_random_entries_through_the_api_keep_every_invariant(world):
    """The same promise for the stored ledger, including unit conversion that needs rounding."""
    project = world.ok("POST", "/projects", {"name": "P"})["id"]
    sites = [world.site(n, project) for n in "AB"]
    sand = world.ok("POST", "/materials", {"name": "Sand", "unit": "m3", "category": "SAND"})["id"]
    saved = 0
    for n in range(120):
        site = sites[n % 2]
        line = {"material_id": sand, "qty": str(Decimal(n * 37 % 90 + 1) / 8),
                "unit": ("brass", "cft", "m3")[n % 3]}
        kind = n * 13 % 5
        if kind < 2:
            r = world.call("POST", "/receipts", {"site_id": site, "lines": [line]})
        elif kind == 2:
            r = world.call("POST", "/inventory/issues", {"site_id": site, **line})
        elif kind == 3:
            r = world.call("POST", "/inventory/returns", {"site_id": site, **line})
        else:
            r = world.call("POST", "/transfers", {"from_site_id": site,
                                                  "to_site_id": sites[1 - n % 2], **line})
        assert r.status_code == 201 or r.json()["error"]["code"] == "NEGATIVE_STOCK", r.text
        saved += r.status_code == 201
    assert saved > 80
    world.healthy()
    assert world.ok("GET", f"/inventory/ledger?site_id={sites[0]}")["items"][0][
        "occurred_at"] >= days(-1)
