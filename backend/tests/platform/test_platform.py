from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import insert, text

from app.core.config import Settings
from app.infrastructure.db import models as m
from app.infrastructure.db.tenant import Database, create_outbox_engine
from app.main import create_app, lifespan
from app.outbox import relay_pending_events


async def test_health_endpoints() -> None:
    app = create_app()
    async with (
        lifespan(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client,
    ):
        assert (await client.get("/healthz")).json() == {"status": "ok"}
        ready = await client.get("/readyz")
        assert (ready.status_code, ready.json()) == (200, {"database": "ok", "redis": "ok"})
        await app.state.database.dispose()
        app.state.database.ping = _fail
        broken = await client.get("/readyz")
        assert broken.status_code == 503
        assert broken.json()["database"] == "unavailable"


async def _fail() -> None:
    raise ConnectionError("password=hunter2")


@pytest.mark.safety
async def test_outbox_publishes_each_event_once_and_keeps_unknown_ones(
    database: Database, settings: Settings
) -> None:
    """The one test that commits, because the relay uses its own connection.

    Each run leaves behind an empty sandbox organisation and two published events.
    """
    if settings.outbox_database_url is None:
        pytest.skip("OUTBOX_DATABASE_URL is not set")
    org_id, known, unknown = uuid.uuid4(), f"test.{uuid.uuid4()}", f"test.{uuid.uuid4()}"
    async with database.tenant_session(org_id) as session:
        await session.execute(
            insert(m.Organization).values(
                id=org_id, name="Outbox test", industry_template="civil_rcc", is_sandbox=True
            )
        )
        for event_type in (known, unknown):
            session.add(
                m.OutboxEvent(
                    org_id=org_id,
                    event_type=event_type,
                    queue="rules",
                    aggregate_type="x",
                    aggregate_id=org_id,
                    payload={"n": 1},
                )
            )
    sent: list[tuple[str, dict[str, Any]]] = []

    def send(name: str, **options: Any) -> None:
        sent.append((name, options))

    try:
        assert await relay_pending_events(settings, frozenset({known}), send) == 1
        assert await relay_pending_events(settings, frozenset({known}), send) == 0
        assert [name for name, _ in sent] == [known]
        assert sent[0][1]["queue"] == "rules"
        assert sent[0][1]["kwargs"]["org_id"] == str(org_id)
        assert sent[0][1]["kwargs"]["payload"] == {"n": 1}
    finally:
        # app_user cannot delete outbox rows, so publish the leftover to keep the queue clean.
        engine = create_outbox_engine(settings)
        async with engine.begin() as connection:
            await connection.execute(
                text("UPDATE outbox_events SET published_at = now() WHERE event_type = :name"),
                {"name": unknown},
            )
        await engine.dispose()
