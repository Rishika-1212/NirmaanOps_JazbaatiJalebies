"""Celery: four queues, fourteen jobs and the nightly schedule.

    celery -A app.workers.celery_app worker -Q interactive,documents,rules,exports
    celery -A app.workers.celery_app beat
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import httpx
from celery import Celery
from celery.schedules import crontab
from celery.signals import setup_logging
from kombu import Queue
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.application import jobs
from app.application.command_router import Application
from app.config import Settings
from app.container import build_application
from app.logs import configure_logging

log = logging.getLogger("nirmaanops.worker")

# job -> (queue, needs a record id)
JOBS: dict[str, tuple[str, bool]] = {
    "extract_document": ("documents", True),
    "match_evidence": ("documents", True),
    "detect_price": ("rules", True),
    "check_engineering": ("rules", True),
    "check_productivity": ("rules", True),
    "correlate_risk": ("rules", False),
    "send_whatsapp": ("interactive", True),
    "build_tally_xml": ("exports", True),
    "build_brief": ("exports", False),
    "refresh_baselines": ("rules", False),
    "verify_balances": ("rules", False),
    "expire_actions": ("interactive", False),
    "purge_uploads": ("exports", False),
    "purge_expired": ("exports", False),
}

celery_app = Celery("nirmaanops", broker=os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
celery_app.conf.update(
    task_queues=[Queue(q) for q in ("interactive", "documents", "rules", "exports")],
    task_default_queue="interactive",
    task_ignore_result=True,
    task_acks_late=True,  # a job lost with its worker runs again; every job tolerates that
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=120,
    task_time_limit=150,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 600},
    timezone="Asia/Kolkata",
    beat_schedule={
        "expire-actions": {"task": "expire_actions.all", "schedule": 60.0},
        "purge-uploads": {"task": "purge_uploads.all", "schedule": crontab(minute=15)},
        "refresh-baselines": {"task": "refresh_baselines.all",
                              "schedule": crontab(hour=1, minute=10)},
        "verify-balances": {"task": "verify_balances.all",
                            "schedule": crontab(hour=1, minute=40)},
        "correlate-risk": {"task": "correlate_risk.all", "schedule": crontab(hour=2, minute=10)},
        "purge-expired": {"task": "purge_expired.all", "schedule": crontab(hour=2, minute=40)},
        "build-brief": {"task": "build_brief.all", "schedule": crontab(hour=6, minute=30)},
    },
)


@setup_logging.connect
def _logging(**_: Any) -> None:
    configure_logging(os.environ.get("LOG_LEVEL", "INFO").upper())


async def _with_application(work: Callable[[Application], Awaitable[Any]]) -> Any:
    # A fresh event loop per job, so connections must not outlive it.
    settings = Settings.from_env()
    engine = create_async_engine(settings.database_url, poolclass=NullPool, hide_parameters=True)
    try:
        async with httpx.AsyncClient(timeout=20) as http:
            return await work(build_application(settings, engine, http))
    finally:
        await engine.dispose()


def run_job(name: str, org_id: str, *ids: str) -> Any:
    fn = getattr(jobs, name)
    result = asyncio.run(_with_application(
        lambda app: fn(app, UUID(org_id), *(UUID(i) for i in ids))))
    if name == "verify_balances" and result is False:
        log.error("stock invariants failed", extra={"job": name, "org_id": org_id})
    return result


def _register(name: str, queue: str) -> None:
    @celery_app.task(
        name=name, queue=queue, autoretry_for=(Exception,), retry_backoff=5, retry_backoff_max=300,
        retry_jitter=True, max_retries=5)
    def job(org_id: str, *ids: str) -> None:
        run_job(name, org_id, *ids)
        log.info("job done", extra={"job": name, "queue": queue, "org_id": org_id})

    if JOBS[name][1]:
        return

    # The scheduled form starts one job per organisation, so one failure stays contained.
    @celery_app.task(name=f"{name}.all", queue=queue)
    def for_all() -> None:
        for org_id in asyncio.run(_with_application(lambda app: app.services.db.org_ids())):
            celery_app.send_task(name, args=[str(org_id)], queue=queue)


for _job, (_queue, _needs_id) in JOBS.items():
    _register(_job, _queue)
