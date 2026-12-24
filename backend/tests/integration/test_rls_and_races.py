"""Tenants stay apart, field roles never see money, and simultaneous requests stay correct."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa

from app.api.deps import _path_names
from app.application.principal import FINANCIAL_FIELDS
from app.infrastructure.db.bootstrap import sync_url
from app.infrastructure.db.schema import metadata
from tests.integration.conftest import World, days


def together(n, fn):
    with ThreadPoolExecutor(n) as pool:
        return list(pool.map(fn, range(n)))


def test_rls_blocks_sql_that_forgets_the_tenant(world, admin):
    import os

    other = World(admin, world.client)
    other.site()
    engine = sa.create_engine(sync_url(os.environ["TEST_DATABASE_URL"]))
    with engine.connect() as conn:
        for name in metadata.tables:
            assert conn.scalar(sa.text(f"select count(*) from {name}")) == 0, name
        conn.execute(sa.text("select set_config('app.org_id', :o, true)"),
                     {"o": str(world.org_id)})
        assert conn.scalar(sa.text("select count(*) from orgs")) == 1
        with pytest.raises(sa.exc.ProgrammingError, match="row-level security"):
            conn.execute(sa.text("insert into projects (id, org_id, name) values (:i, :o, 'x')"),
                         {"i": uuid.uuid4(), "o": other.org_id})
        conn.rollback()
        for table in ("change_events", "stock_ledger"):
            with pytest.raises(sa.exc.ProgrammingError, match="permission denied"):
                conn.execute(sa.text(f"delete from {table}"))
            conn.rollback()


def test_other_tenants_and_other_sites_look_missing(world, admin):
    other = World(admin, world.client)
    theirs = {"site": other.site(), "material": other.cement(), "vendor": other.vendor()}
    site, cement = world.site(), world.cement()
    hidden = world.site("Hidden")
    world.add_user("store", "STOREKEEPER", site)
    line = {"material_id": cement, "qty": "1", "unit": "kg"}
    for body in ({"site_id": theirs["site"], "lines": [line]},
                 {"site_id": site, "vendor_id": theirs["vendor"], "lines": [line]},
                 {"site_id": site, "lines": [{**line, "material_id": theirs["material"]}]},
                 {"site_id": str(uuid.uuid4()), "lines": [line]}):
        world.fails("NOT_FOUND", "POST", "/receipts", body)
    world.fails("NOT_FOUND", "GET", f"/sites/{theirs['site']}")
    world.fails("NOT_FOUND", "GET", f"/sites/{hidden}", who="store")
    world.fails("NOT_FOUND", "POST", "/receipts", {"site_id": hidden, "lines": [line]},
                who="store")
    world.fails("NOT_FOUND", "GET", f"/inventory/balances?site_id={hidden}", who="store")
    assert [s["id"] for s in world.ok("GET", "/sites", who="store")["items"]] == [site]


def _money_keys(value):
    if isinstance(value, dict):
        return {k for k in value if k in FINANCIAL_FIELDS}.union(*map(_money_keys, value.values()))
    if isinstance(value, list):
        return set().union(*map(_money_keys, value)) if value else set()
    return set()


def test_no_field_role_sees_money_on_any_read_route(world):
    """Calls every GET route as a supervisor and a storekeeper on a site with real data."""
    site, cement, vendor = world.site(), world.cement(), world.vendor()
    worker = world.worker("Asha", site, "mason", rate="812.34")
    task = world.task(site, delay_cost_per_day="7654.32", materials={cement: "5"})
    po = world.ok("POST", "/purchase-orders", {"site_id": site, "vendor_id": vendor, "lines": [
        {"material_id": cement, "qty": "10", "unit": "kg", "rate": "912.34"}]})
    world.ok("POST", "/bills", {
        "site_id": site, "vendor_id": vendor, "invoice_no": "1", "invoice_date": days(0),
        "gst_amount": "0", "lines": [{"material_id": cement, "qty": "1", "unit": "kg",
                                      "rate": "912.34"}]})
    world.ok("POST", "/payroll/advances", {"worker_id": worker, "amount": "712.34",
                                           "given_on": days(0)})
    ids = {"/vendors/{id}": vendor, "/workers/{id}": worker, "/tasks/{id}": task,
           "/purchase-orders/{po_id}": po["id"], "/materials/{id}": cement, "/sites/{id}": site}
    paths = world.client.app.openapi()["paths"]
    checked = 0
    for who, role in (("boss", "SUPERVISOR"), ("store", "STOREKEEPER")):
        world.add_user(who, role, site)
        for full, methods in paths.items():
            path = full.removeprefix("/api/v1")
            if "get" not in methods or "/auth/" in path or "webhooks" in path:
                continue
            for name in _path_names(path):
                path = path.replace(f"{{{name}}}", ids.get(path, str(uuid.uuid4())))
            path += f"?task_id={task}&on_date={days(0)}&shift=AM"
            path += f"&from_date={days(0)}&to_date={days(0)}"
            r = world.call("GET", path, who=who)
            assert r.status_code < 500, path
            if r.status_code == 200 and "json" in r.headers["content-type"]:
                checked += 1
                assert not _money_keys(r.json()), path
                for amount in ("812.34", "7654.32", "912.34", "712.34"):
                    assert amount not in json.dumps(r.json()), (path, amount)
    assert checked > 40


def test_two_people_cannot_issue_the_same_stock(world):
    site, cement = world.site(), world.cement()
    world.opening(site, cement, "100")
    codes = [r.status_code for r in together(8, lambda _: world.call(
        "POST", "/inventory/issues",
        {"site_id": site, "material_id": cement, "qty": "30", "unit": "kg"}))]
    assert sorted(codes) == [201] * 3 + [422] * 5
    assert world.stock(site, cement)[0] == "10"
    world.healthy()


def test_same_key_at_the_same_time_runs_once(world):
    site, cement = world.site(), world.cement()
    body = {"site_id": site, "lines": [{"material_id": cement, "qty": "5", "unit": "kg"}]}
    replies = together(8, lambda _: world.call("POST", "/receipts", body, key="same-key-1"))
    for r in replies:
        assert r.status_code == 201 or r.json()["error"]["code"] == "REQUEST_IN_PROGRESS"
    assert world.stock(site, cement)[0] == "5"
    world.fails("IDEMPOTENCY_CONFLICT", "POST", "/receipts", {**body, "challan_no": "9"},
                key="same-key-1")


def test_opposite_transfers_do_not_deadlock(world):
    project = world.ok("POST", "/projects", {"name": "P"})["id"]
    sites = [world.site(n, project) for n in "AB"]
    cement = world.cement()
    for site in sites:
        world.opening(site, cement, "1000")
    replies = together(16, lambda n: world.call("POST", "/transfers", {
        "from_site_id": sites[n % 2], "to_site_id": sites[1 - n % 2], "material_id": cement,
        "qty": "10", "unit": "kg"}))
    assert {r.status_code for r in replies} == {201}, [r.text for r in replies]
    world.healthy()


def test_worker_cannot_be_booked_twice_at_once(world):
    site = world.site()
    asha = world.worker("Asha", site, "mason")
    tasks = [world.task(site, f"T{n}", gang={"mason": 1}) for n in range(6)]
    replies = together(6, lambda n: world.call("POST", "/assignments", {
        "task_id": tasks[n], "worker_ids": [asha], "on_date": days(1), "shift": "FULL"}))
    assert sorted(r.status_code for r in replies) == [201] + [409] * 5


def test_draft_confirmed_twice_at_once_saves_once(world):
    site, cement = world.site(), world.cement()
    draft = world.ok("POST", "/pending-actions", {
        "draft_command": "receipt.create", "channel": "voice", "draft_payload": {
            "site_id": site, "lines": [{"material_id": cement, "qty": "5", "unit": "kg"}]}})
    replies = together(6, lambda _: world.call("POST", f"/pending-actions/{draft['id']}/confirm"))
    assert sorted(r.status_code for r in replies) == [201] + [409] * 5
    assert world.stock(site, cement)[0] == "5"


def test_failed_command_leaves_nothing_behind(world):
    site, cement = world.site(), world.cement()

    def counts():
        return [world.sql(f"select count(*) from {t} where org_id=:o", o=world.org_id)[0][0]
                for t in ("change_events", "outbox_events", "idempotency_keys", "receipts",
                          "stock_ledger")]

    before = counts()
    world.fails("PACK_SIZE_MISSING", "POST", "/receipts", {"site_id": site, "lines": [
        {"material_id": cement, "qty": "5", "unit": "kg"},
        {"material_id": world.ok("POST", "/materials", {"name": "Tiles", "unit": "m2"})["id"],
         "qty": "5", "unit": "box"}]})
    assert [a - b for a, b in zip(counts(), before, strict=True)] == [1, 1, 1, 0, 0]  # the material
