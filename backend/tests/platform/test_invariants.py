"""Behaviour of the database rules, exercised as app_user."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.infrastructure.db import models as m
from app.infrastructure.db.tenant import Database
from tests.platform.conftest import WORK_DATE, Company, rejects, scalar

pytestmark = pytest.mark.safety


# ------------------------------------------------------------------- tenant isolation
async def test_tenants_cannot_see_or_touch_each_other(
    connection: AsyncConnection, new_company: Callable[[], Awaitable[Company]]
) -> None:
    first, second = await new_company(), await new_company()
    assert await scalar(connection, "SELECT count(*) FROM sites") == 2
    seen = await scalar(connection, "SELECT count(*) FROM sites WHERE org_id = :org", org=first.org_id)
    assert seen == 0
    changed = await connection.execute(
        text("UPDATE sites SET name = 'x' WHERE id = :id"), {"id": first.site_a}
    )
    assert changed.rowcount == 0

    second.org_id, own = first.org_id, second.org_id
    error = await rejects(connection, second.add(m.Project, code="X", name="X"))
    assert "row-level security" in error
    second.org_id = own


async def test_rows_cannot_point_at_another_tenant(
    connection: AsyncConnection, new_company: Callable[[], Awaitable[Company]]
) -> None:
    first, second = await new_company(), await new_company()
    error = await rejects(connection, second.add(m.Site, project_id=first.project, code="X", name="X"))
    assert "fk_sites_project_id" in error


async def test_no_tenant_means_no_rows(connection: AsyncConnection, company: Company) -> None:
    await connection.execute(text("SELECT set_config('app.org_id', '', true)"))
    assert await scalar(connection, "SELECT count(*) FROM organizations") == 0
    assert await scalar(connection, "SELECT count(*) FROM v_site_material_stock") == 0


async def test_pooled_connections_forget_the_tenant(database: Database) -> None:
    async def current(org_id: uuid.UUID) -> tuple[str, str]:
        async with database.tenant_session(org_id) as session:
            before = await session.scalar(text("SELECT current_setting('app.org_id')"))
            await asyncio.sleep(0.001)
            after = await session.scalar(text("SELECT current_setting('app.org_id')"))
            return str(before), str(after)

    org_ids = [uuid.uuid4() for _ in range(60)]
    assert await asyncio.gather(*map(current, org_ids)) == [(str(o), str(o)) for o in org_ids]
    async with database.engine.connect() as connection:
        assert await scalar(connection, "SELECT COALESCE(current_setting('app.org_id', true), '')") == ""


async def test_tenant_survives_a_commit_inside_a_session(database: Database) -> None:
    org_id = uuid.uuid4()
    async with database._sessions(info={"org_id": org_id}) as session:
        for _ in range(2):
            assert await session.scalar(text("SELECT current_setting('app.org_id')")) == str(org_id)
            await session.commit()


async def test_session_without_tenant_is_refused(database: Database) -> None:
    async with database._sessions() as session:
        with pytest.raises(RuntimeError, match="without an org_id"):
            await session.execute(select(m.Site))


async def test_auth_lookup_works_before_the_tenant_is_known(
    connection: AsyncConnection, company: Company
) -> None:
    await connection.execute(text("SELECT set_config('app.org_id', '', true)"))
    row = (
        (await connection.execute(text("SELECT * FROM auth_lookup(:phone)"), {"phone": company.phone}))
        .mappings()
        .one()
    )
    assert dict(row) == {
        "user_id": company.user,
        "org_id": company.org_id,
        "credential_hash": "hash",
        "is_active": True,
    }


# ------------------------------------------------------------------- ledgers
async def test_ledger_rows_cannot_change(connection: AsyncConnection, company: Company) -> None:
    await company.log_progress("4")
    for statement in ("UPDATE progress_logs SET output_qty = 9", "DELETE FROM progress_logs"):
        assert "permission denied" in await rejects(connection, connection.execute(text(statement)))


async def test_ledger_trigger_guards_every_ledger(connection: AsyncConnection) -> None:
    guarded = (
        await connection.execute(
            text(
                "SELECT c.relname, count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "JOIN pg_proc p ON p.oid = t.tgfoid WHERE p.proname = 'forbid_mutation' GROUP BY 1"
            )
        )
    ).all()
    assert {name: count for name, count in guarded} == dict.fromkeys(m.LEDGER_TABLES, 2)


async def test_corrections_are_reversals_and_happen_once(
    connection: AsyncConnection, company: Company
) -> None:
    await company.log_progress("4")
    wrong = await company.log_progress("3")
    await company.log_progress("-3", reverses=wrong)
    remaining = await scalar(connection, "SELECT remaining_qty FROM v_task_remaining_qty")
    assert remaining == Decimal("6.000")
    assert "uq_progress_logs_reverses_id" in await rejects(
        connection, company.log_progress("-3", reverses=wrong)
    )
    assert "output_qty_sign" in await rejects(connection, company.log_progress("-1"))


async def test_stock_view_sums_the_ledger(connection: AsyncConnection, company: Company) -> None:
    await company.add_stock("OPENING", "15")
    await company.add_stock("CONSUMPTION", "-4.5")
    rows = await connection.execute(text("SELECT site_id, stock_qty_base FROM v_site_material_stock"))
    assert {site: stock for site, stock in rows} == {company.site_a: Decimal("10.5"), company.site_b: 0}
    assert "qty_delta_direction" in await rejects(connection, company.add_stock("CONSUMPTION", "4"))


# ------------------------------------------------------------------- scheduling
@pytest.mark.parametrize(
    ("first", "second", "allowed"),
    [
        ("AM", "PM", True),
        ("AM", "AM", False),
        ("FULL", "AM", False),
        ("PM", "FULL", False),
        ("FULL", "FULL", False),
    ],
)
async def test_double_booking(
    connection: AsyncConnection, company: Company, first: str, second: str, allowed: bool
) -> None:
    equipment = await company.add(m.SiteEquipment, name="JCB", equipment_type="EXCAVATOR")

    def book(model: Any, slot: str, site: uuid.UUID, **values: Any) -> Awaitable[uuid.UUID]:
        if model is m.SiteAssignment:
            values |= {"worker_id": company.worker, "day_fraction": Decimal(1 if slot == "FULL" else "0.5")}
        else:
            values |= {"equipment_id": equipment}
        return company.add(model, site_id=site, work_date=WORK_DATE, shift_slot=slot, **values)

    for model in (m.SiteAssignment, m.EquipmentAssignment):
        await book(model, first, company.site_a)
        if allowed:
            await book(model, second, company.site_b)
        else:
            assert "double_booking" in await rejects(connection, book(model, second, company.site_b))
            await book(model, second, company.site_b, status="CANCELLED")


# ------------------------------------------------------------------- other rules
async def test_named_checks(connection: AsyncConnection, company: Company) -> None:
    now = datetime.now(UTC)
    vendor = await company.add(m.Vendor, name="V")
    bill = {
        "vendor_id": vendor,
        "invoice_no": "1",
        "invoice_date": WORK_DATE,
        "subtotal": 1,
        "total_amount": 1,
    }
    await company.add(m.VendorBill, **bill)
    place = {"site_id": company.site_a, "material_id": company.material}
    session = await company.add(m.ConversationSession, user_id=company.user, channel="WEB", lang="hi")
    action = {
        "session_id": session,
        "user_id": company.user,
        "action_type": "LOG_PROGRESS",
        "status": "AWAITING_CONFIRMATION",
        "expires_at": now,
    }
    await company.add(m.PendingAction, **action)
    case = {"case_key": "k", "title": "t", "severity": "WARN"}
    await company.add(m.RiskCase, **case)
    message = {
        "wa_message_id": str(uuid.uuid4()),
        "direction": "INBOUND",
        "phone": "1",
        "message_type": "text",
        "status": "RECEIVED",
    }
    await company.add(m.WhatsappMessage, **message)
    head_count = {
        "site_id": company.site_a,
        "skill_code": "MASON",
        "work_date": WORK_DATE,
        "status": "PRESENT",
        "source": "WEB",
        "logged_by": company.user,
    }
    await company.add(m.AttendanceLog, **head_count, head_count=12)

    cases: list[tuple[Any, dict[str, Any], str]] = [
        (m.VendorBill, bill, "uq_vendor_bills_org_id_vendor_id_invoice_no"),
        (m.VendorBill, {**bill, "invoice_no": "2", "status": "APPROVED"}, "approved_has_approver"),
        (m.StockBalance, {**place, "book_qty_base": -1}, "book_qty_not_negative"),
        (
            m.StockTransfer,
            {
                "from_site_id": company.site_a,
                "to_site_id": company.site_a,
                "material_id": company.material,
                "qty_base": 1,
                "requested_by": company.user,
            },
            "sites_differ",
        ),
        (m.PendingAction, action, "one_active_action"),
        (m.RiskCase, case, "one_open_case"),
        (m.WhatsappMessage, message, "uq_whatsapp_messages_wa_message_id_direction"),
        (
            m.AttendanceLog,
            {**head_count, "worker_id": company.worker, "head_count": 2},
            "named_worker_counts_once",
        ),
        (m.RipplePreview, {"trigger_type": "NOPE", "requested_by": company.user}, "trigger_type_valid"),
    ]
    for model, values, constraint in cases:
        assert constraint in await rejects(connection, company.add(model, **values))
    await company.add(m.RipplePreview, trigger_type="COMPOSABLE", requested_by=company.user)
    await company.add(m.RiskCase, **case, status="RESOLVED")


async def test_external_keys_are_unique_only_when_present(
    connection: AsyncConnection, company: Company
) -> None:
    worker = {"full_name": "W", "skill_code": "MASON", "daily_wage": 1}
    await company.add(m.Worker, **worker)
    await company.add(m.Worker, **worker, external_key="w1")
    error = await rejects(connection, company.add(m.Worker, **worker, external_key="w1"))
    assert "uq_workers_external_key" in error
    assert await connection.scalar(select(func.count()).select_from(m.Worker)) == 3
