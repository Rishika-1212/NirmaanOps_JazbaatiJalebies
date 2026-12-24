"""Transactional outbox relay. Run with ``python -m app.workers.relay``.

Once a second it takes saved but unannounced changes, tells connected screens through Redis
Pub/Sub, and starts follow-up jobs. Several copies can run at once; each row goes to one of them.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import signal
from typing import Any
from uuid import UUID

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import create_async_engine

from app.application.command_router import Application
from app.application.jobs import relay_outbox
from app.config import Settings
from app.container import build_application
from app.logs import configure_logging
from app.workers.celery_app import JOBS, celery_app

log = logging.getLogger("nirmaanops.relay")
POLL_SECONDS = 1.0


async def relay_once(app: Application, redis: Redis) -> int:
    async def publish(org_id: UUID, event: dict[str, Any]) -> None:
        await redis.publish(f"rt:{org_id}", json.dumps(event))

    def enqueue(job: str, *args: str) -> None:
        celery_app.send_task(job, args=list(args), queue=JOBS[job][0])

    sent = 0
    for org_id in await app.services.db.org_ids():
        try:
            sent += await relay_outbox(app, org_id, publish, enqueue)
        except Exception:  # one organisation's trouble must not stop the others
            log.exception("relay failed", extra={"org_id": str(org_id)})
    return sent


async def main() -> None:
    settings = Settings.from_env()
    configure_logging(settings.log_level)
    engine = create_async_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
    redis = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=5)
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):  # Windows
            asyncio.get_running_loop().add_signal_handler(name, stop.set)
    async with httpx.AsyncClient() as http:
        app = build_application(settings, engine, http)
        log.info("relay started")
        while not stop.is_set():
            try:
                sent = await relay_once(app, redis)
            except Exception:  # keep polling through a database or Redis outage
                log.exception("relay failed")
                sent = 0
            if sent == 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), POLL_SECONDS)
    await redis.aclose()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
