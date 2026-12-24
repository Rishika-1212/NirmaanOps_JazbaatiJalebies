"""Celery application, used by both the worker and the beat containers.

Feature tasks: define them in their own modules and list those modules in ``include``.
Route each task to one of the four queues.
"""

from __future__ import annotations

import asyncio

from celery import Celery

from app.core.config import get_settings
from app.outbox import relay_pending_events

settings = get_settings()

celery_app = Celery("nirmaanops", broker=settings.redis_url.get_secret_value(), include=[])
celery_app.conf.update(
    task_default_queue="interactive",
    task_ignore_result=True,
    # Acknowledge after the work is done, so a crashed worker's job runs again. Tasks must
    # therefore be idempotent.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
    beat_schedule={
        "relay-outbox": {
            "task": "platform.relay_outbox",
            "schedule": settings.outbox_poll_seconds,
            # Do not let runs pile up while the worker is busy or down.
            "options": {"queue": "interactive", "expires": settings.outbox_poll_seconds},
        },
    },
)


@celery_app.task(name="platform.relay_outbox")  # type: ignore[untyped-decorator]
def relay_outbox() -> int:
    known = frozenset(name for name in celery_app.tasks if not name.startswith(("celery.", "platform.")))
    return asyncio.run(relay_pending_events(settings, known, celery_app.send_task))
