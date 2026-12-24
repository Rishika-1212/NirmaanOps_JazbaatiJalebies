"""Transactional outbox: turns committed outbox_events rows into Celery tasks.

A request writes its business rows and an OutboxEvent in one transaction, so an event exists
exactly when the change does. ``event_type`` is the name of the Celery task that handles it.

Delivery is at least once: if the relay dies between sending and committing, the event is sent
again with the same task ID. Handlers must be idempotent.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select, update

from app.core.config import Settings
from app.infrastructure.db.models import OutboxEvent
from app.infrastructure.db.tenant import create_outbox_engine

logger = logging.getLogger(__name__)


async def relay_pending_events(
    settings: Settings, known_tasks: frozenset[str], send_task: Callable[..., Any]
) -> int:
    """Publishes one batch and returns its size.

    Events without a registered handler stay in the table until one is deployed.
    """
    if not known_tasks:
        return 0
    engine = create_outbox_engine(settings)
    try:
        async with engine.begin() as connection:
            events = (
                await connection.execute(
                    select(OutboxEvent.__table__)
                    .where(
                        OutboxEvent.published_at.is_(None),
                        OutboxEvent.available_at <= func.now(),
                        OutboxEvent.event_type.in_(known_tasks),
                    )
                    .order_by(OutboxEvent.created_at)
                    .limit(settings.outbox_batch_size)
                    # Several relays may run at once without taking the same row.
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for event in events:
                send_task(
                    event.event_type,
                    kwargs={
                        "org_id": str(event.org_id),
                        "event_id": str(event.id),
                        "aggregate_id": str(event.aggregate_id),
                        "payload": event.payload,
                    },
                    queue=event.queue,
                    task_id=str(event.id),
                )
            if events:
                await connection.execute(
                    update(OutboxEvent)
                    .where(OutboxEvent.id.in_([event.id for event in events]))
                    .values(published_at=func.now())
                )
    finally:
        await engine.dispose()
    if events:
        logger.info("Relayed %d outbox events", len(events))
    return len(events)
