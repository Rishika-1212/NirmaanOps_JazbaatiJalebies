"""Shared fixtures.

Database tests use the migrated database at DATABASE_URL as app_user, exactly like the
application. Each runs in a transaction that is rolled back; the outbox test in
test_platform.py is the one exception.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import Settings, get_settings
from app.infrastructure.db import models as m
from app.infrastructure.db.tenant import Database, set_tenant

WORK_DATE = date(2030, 1, 7)
DEMO_DATA = Path(__file__).parents[1] / "app" / "seed" / "data" / "demo"


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()


@pytest.fixture(scope="session")
async def database(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


@pytest.fixture
async def connection(database: Database) -> AsyncIterator[AsyncConnection]:
    async with database.engine.connect() as connection:
        transaction = await connection.begin()
        yield connection
        await transaction.rollback()


class Company:
    """One organisation with two sites, a user, a task, a material and a worker."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection
        self.org_id = uuid.uuid4()

    async def add(self, model: Any, **values: Any) -> uuid.UUID:
        row_id = uuid.uuid4()
        if model is not m.Organization:
            values["org_id"] = self.org_id
        await self.connection.execute(insert(model).values(**{"id": row_id, **values}))
        return row_id

    async def enter(self) -> None:
        await set_tenant(self.connection, self.org_id)

    async def create(self) -> Company:
        await self.enter()
        unit = select(m.Unit.id).where(m.Unit.code == "CUM").scalar_subquery()
        self.phone = f"+91{uuid.uuid4().int % 10**10:010}"
        await self.add(m.Organization, id=self.org_id, name="Test", industry_template="civil_rcc")
        self.user = await self.add(m.User, full_name="U", phone=self.phone, credential_hash="hash")
        self.project = await self.add(m.Project, code="P", name="P")
        self.site_a = await self.add(m.Site, project_id=self.project, code="A", name="A")
        self.site_b = await self.add(m.Site, project_id=self.project, code="B", name="B")
        self.material = await self.add(
            m.Material, code="SAND", name="Sand", category="AGGREGATE", base_unit_id=unit
        )
        self.task = await self.add(
            m.TaskBoq,
            site_id=self.site_a,
            code="T",
            description="T",
            element_type="SLAB",
            unit_id=unit,
            planned_qty=10,
        )
        self.worker = await self.add(m.Worker, full_name="W", skill_code="MASON", daily_wage=1)
        return self

    async def log_progress(self, quantity: str, reverses: uuid.UUID | None = None) -> uuid.UUID:
        return await self.add(
            m.ProgressLog,
            site_id=self.site_a,
            task_id=self.task,
            log_date=WORK_DATE,
            output_qty=quantity,
            source="WEB",
            logged_by=self.user,
            reverses_id=reverses,
        )

    async def add_stock(self, event_type: str, quantity: str) -> uuid.UUID:
        return await self.add(
            m.InventoryEvent,
            site_id=self.site_a,
            material_id=self.material,
            event_type=event_type,
            qty_delta_base=quantity,
            event_date=WORK_DATE,
            logged_by=self.user,
        )


@pytest.fixture
def new_company(connection: AsyncConnection) -> Callable[[], Awaitable[Company]]:
    async def create() -> Company:
        return await Company(connection).create()

    return create


@pytest.fixture
async def company(new_company: Callable[[], Awaitable[Company]]) -> Company:
    return await new_company()


async def rejects(connection: AsyncConnection, action: Awaitable[Any]) -> str:
    """Runs an action that must fail and returns the database error; the transaction survives."""
    savepoint = await connection.begin_nested()
    try:
        await action
    except Exception as error:
        await savepoint.rollback()
        return str(error)
    await savepoint.rollback()
    raise AssertionError("the database accepted something it must reject")


async def scalar(connection: AsyncConnection, query: str, **values: Any) -> Any:
    return (await connection.execute(text(query), values)).scalar_one()
