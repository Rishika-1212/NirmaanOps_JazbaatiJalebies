"""Database access with tenant isolation.

Three logins, never shared:

* ``app_user``         every API request and background job; owns nothing, no BYPASSRLS
* ``migration_owner``  Alembic only (see alembic/env.py)
* ``outbox_relay``     reads outbox_events across tenants and marks rows as published

Row-level security compares ``org_id`` with the setting ``app.org_id``. The setting is made
transaction-local at the start of *every* transaction, so it disappears at commit or
rollback and a pooled connection cannot carry one tenant into the next request.

    async with database.tenant_session(org_id) as session:
        session.add(...)
        # commits on success, rolls back on error
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, SessionTransaction
from sqlalchemy.pool import NullPool

from app.core.config import Settings

ORG_ID_KEY = "org_id"

# set_config(..., true) is SET LOCAL in a form that accepts a bound parameter.
_SET_ORG = text("SELECT set_config('app.org_id', :org_id, true)")


class TenantSession(Session):
    """Sync session behind AsyncSession; refuses to run without a tenant."""


@event.listens_for(TenantSession, "after_begin")
def _bind_tenant(session: Session, _tx: SessionTransaction, connection: Connection) -> None:
    org_id = session.info.get(ORG_ID_KEY)
    if not isinstance(org_id, uuid.UUID):
        raise RuntimeError("Tenant session opened without an org_id; use Database.tenant_session()")
    connection.execute(_SET_ORG, {"org_id": str(org_id)})


async def set_tenant(connection: AsyncConnection, org_id: uuid.UUID) -> None:
    """For code that works on a plain connection. Call it inside each transaction."""
    await connection.execute(_SET_ORG, {"org_id": str(org_id)})


@dataclass(frozen=True, slots=True)
class AuthIdentity:
    user_id: uuid.UUID
    org_id: uuid.UUID
    credential_hash: str | None
    is_active: bool


class Database:
    """The app_user engine. Create one per process and dispose of it on shutdown."""

    def __init__(self, settings: Settings) -> None:
        self.engine: AsyncEngine = create_async_engine(
            settings.database_url.get_secret_value(),
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_pre_ping=True,
            hide_parameters=settings.is_production,
        )
        self._sessions = async_sessionmaker(
            self.engine, class_=AsyncSession, sync_session_class=TenantSession, expire_on_commit=False
        )

    @asynccontextmanager
    async def tenant_session(self, org_id: uuid.UUID) -> AsyncIterator[AsyncSession]:
        """One unit of work for one organisation."""
        async with self._sessions(info={ORG_ID_KEY: org_id}) as session, session.begin():
            yield session

    async def find_identity_by_phone(self, phone: str) -> AuthIdentity | None:
        """Sign-in lookup, for when the tenant is not known yet."""
        return await self._find_identity("SELECT * FROM auth_lookup(:value)", phone)

    async def find_identity_by_google_sub(self, google_sub: str) -> AuthIdentity | None:
        return await self._find_identity("SELECT * FROM auth_lookup_google(:value)", google_sub)

    async def _find_identity(self, query: str, value: str) -> AuthIdentity | None:
        async with self.engine.connect() as connection:
            row = (await connection.execute(text(query), {"value": value})).mappings().first()
        return None if row is None else AuthIdentity(**row)

    async def ping(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def dispose(self) -> None:
        await self.engine.dispose()


def create_outbox_engine(settings: Settings, **options: Any) -> AsyncEngine:
    """Engine for the outbox_relay role. Unpooled: each Celery run has its own event loop."""
    if settings.outbox_database_url is None:
        raise RuntimeError("OUTBOX_DATABASE_URL is not set for this process")
    return create_async_engine(settings.outbox_database_url.get_secret_value(), poolclass=NullPool, **options)
