"""PostgreSQL implementation of the ``Tx`` and ``Database`` ports."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.application.errors import conflict, invalid, not_found
from app.application.ports import Page, Row, Where
from app.domain.common import plain
from app.infrastructure.db.schema import metadata

OPS: dict[str, Any] = {
    "in": lambda c, v: c.in_(v), "ne": lambda c, v: c != v, "gte": lambda c, v: c >= v,
    "gt": lambda c, v: c > v, "lte": lambda c, v: c <= v, "lt": lambda c, v: c < v,
    "isnull": lambda c, v: c.is_(None) if v else c.is_not(None),
    "overlap": lambda c, v: c.overlap(v),
}


def encode_cursor(created_at: datetime, id: UUID) -> str:
    raw = json.dumps([created_at.isoformat(), str(id)]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        at, id = json.loads(raw)
        return datetime.fromisoformat(at), UUID(id)
    except (ValueError, TypeError, AttributeError):
        raise invalid("cursor", "is not valid") from None


class PgTx:
    def __init__(self, conn: AsyncConnection, org_id: UUID) -> None:
        self.conn = conn
        self.org_id = org_id

    def _mine(self, t: sa.Table) -> sa.ColumnElement[bool]:
        return (t.c.id if t.name == "orgs" else t.c.org_id) == self.org_id

    def _where(self, t: sa.Table, where: Where | None) -> list[sa.ColumnElement[bool]]:
        clauses = [self._mine(t)]
        for key, value in (where or {}).items():
            name, _, op = key.partition("__")
            clauses.append(OPS[op](t.c[name], value) if op else t.c[name] == value)
        return clauses

    @staticmethod
    def _values(t: sa.Table, values: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for key, value in values.items():
            if isinstance(t.c[key].type, JSONB):
                value = sa.null() if value is None else plain(value)
            out[key] = value
        return out

    async def get(self, entity: str, id: UUID, *, lock: bool = False) -> Row | None:
        rows = await self.find(entity, {"id": id}, lock=lock)
        return rows[0] if rows else None

    async def find(
        self, entity: str, where: Where | None = None, *, order: str = "created_at",
        desc: bool = False, limit: int | None = None, lock: bool = False,
        skip_locked: bool = False,
    ) -> list[Row]:
        t = metadata.tables[entity]
        columns = [t.c[order], t.c.id]
        stmt = sa.select(t).where(*self._where(t, where)).order_by(
            *(c.desc() if desc else c for c in columns)
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        if lock:
            stmt = stmt.with_for_update(skip_locked=skip_locked)
        return [dict(r) for r in (await self.conn.execute(stmt)).mappings()]

    async def page(self, entity: str, where: Where, *, limit: int, cursor: str | None) -> Page:
        t = metadata.tables[entity]
        clauses = self._where(t, where)
        if cursor:
            at, id = decode_cursor(cursor)
            clauses.append(sa.tuple_(t.c.created_at, t.c.id) < sa.tuple_(at, id))
        stmt = (
            sa.select(t).where(*clauses).order_by(t.c.created_at.desc(), t.c.id.desc())
            .limit(limit + 1)
        )
        rows = [dict(r) for r in (await self.conn.execute(stmt)).mappings()]
        more = len(rows) > limit
        rows = rows[:limit]
        return Page(rows, encode_cursor(rows[-1]["created_at"], rows[-1]["id"]) if more else None)

    async def count(self, entity: str, where: Where | None = None) -> int:
        t = metadata.tables[entity]
        stmt = sa.select(sa.func.count()).select_from(t).where(*self._where(t, where))
        return int(await self.conn.scalar(stmt) or 0)

    async def totals(
        self, entity: str, sums: Sequence[str], by: Sequence[str] = (), where: Where | None = None
    ) -> list[Row]:
        t = metadata.tables[entity]
        keys = [t.c[name] for name in by]
        added = [sa.func.coalesce(sa.func.sum(t.c[s]), 0).label(s) for s in sums]
        stmt = sa.select(*keys, *added).where(*self._where(t, where)).group_by(*keys)
        return [dict(r) for r in (await self.conn.execute(stmt)).mappings()]

    async def insert(self, entity: str, /, **values: Any) -> Row:
        t = metadata.tables[entity]
        values.setdefault("id", uuid4())
        stmt = t.insert().values(org_id=self.org_id, **self._values(t, values)).returning(t)
        try:
            return dict((await self.conn.execute(stmt)).mappings().one())
        except IntegrityError as exc:
            code = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
            if code == "23505":
                raise conflict("ALREADY_EXISTS", "This is already recorded.") from None
            if code == "23P01":
                raise conflict("DOUBLE_BOOKING", "This resource is already booked for that slot.") from None
            raise

    async def update(self, entity: str, id: UUID, /, **values: Any) -> Row:
        t = metadata.tables[entity]
        stmt = (
            t.update().where(t.c.id == id, self._mine(t)).values(self._values(t, values))
            .returning(t)
        )
        try:
            row = (await self.conn.execute(stmt)).mappings().one_or_none()
        except IntegrityError as exc:
            code = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
            if code == "23505":
                raise conflict("ALREADY_EXISTS", "This is already recorded.") from None
            if code == "23P01":
                raise conflict("DOUBLE_BOOKING", "This resource is already booked for that slot.") from None
            raise
        if row is None:
            raise not_found()
        return dict(row)

    async def delete(self, entity: str, where: Where) -> int:
        t = metadata.tables[entity]
        return (await self.conn.execute(t.delete().where(*self._where(t, where)))).rowcount

    async def lock_balances(
        self, pairs: Iterable[tuple[UUID, UUID]]
    ) -> dict[tuple[UUID, UUID], Row]:
        """Lock balances one by one in ``(site_id, material_id)`` order, creating missing ones.

        Every writer uses this same order, so two of them cannot deadlock.
        """
        t = metadata.tables["stock_balances"]
        locked = {}
        for site_id, material_id in sorted(set(pairs)):
            await self.conn.execute(
                pg_insert(t).values(
                    id=uuid4(), org_id=self.org_id, site_id=site_id, material_id=material_id
                ).on_conflict_do_nothing(index_elements=["org_id", "site_id", "material_id"])
            )
            locked[(site_id, material_id)] = (await self.find(
                "stock_balances", {"site_id": site_id, "material_id": material_id}, lock=True
            ))[0]
        return locked

    async def try_lock(self, name: str) -> bool:
        key = int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], signed=True)
        return bool(await self.conn.scalar(sa.select(sa.func.pg_try_advisory_xact_lock(key))))


class PgDatabase:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def tenant(self, org_id: UUID) -> AsyncIterator[PgTx]:
        """One transaction bound to one tenant. Commits on success, rolls back on any error."""
        async with self.engine.begin() as conn:
            await bind_tenant(conn, org_id)
            yield PgTx(conn, org_id)

    async def org_ids(self) -> list[UUID]:
        async with self.engine.connect() as conn:
            return list((await conn.execute(sa.text("SELECT org_id FROM worker_org_ids()")))
                        .scalars())

    async def find_user_by_phone(self, phone: str) -> tuple[UUID, UUID] | None:
        async with self.engine.connect() as conn:
            row = (await conn.execute(
                sa.text("SELECT user_id, org_id FROM auth_lookup(:phone)"), {"phone": phone}
            )).one_or_none()
        return (row.user_id, row.org_id) if row else None


async def bind_tenant(conn: AsyncConnection, org_id: UUID) -> None:
    """Same effect as SET LOCAL, which cannot take a bound parameter."""
    await conn.execute(sa.text("SELECT set_config('app.org_id', :org, true)"), {"org": str(org_id)})
