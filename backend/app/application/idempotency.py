"""Replay protection. Works inside the command's own transaction, so a key and its effects are
saved together or not at all."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timedelta
from typing import Any

from app.application.errors import AppError
from app.application.ports import Row, Tx
from app.application.schemas import CommandEnvelope
from app.domain.common import plain

RETENTION = timedelta(days=14)


def request_hash(envelope: CommandEnvelope) -> bytes:
    body = json.dumps(plain({
        "command": envelope.command, "schema_version": envelope.schema_version,
        "actor_id": envelope.actor_id, "payload": envelope.payload,
    }), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).digest()


async def claim(tx: Tx, envelope: CommandEnvelope, now: datetime) -> Row | None:
    """Return the saved response on a replay, or ``None`` if the command should run."""
    if not await tx.try_lock(f"idem:{envelope.org_id}:{envelope.idempotency_key}"):
        raise AppError(
            409, "REQUEST_IN_PROGRESS", "This request is still being processed.",
            "error.idempotency.in_progress",
        )
    saved = await tx.find("idempotency_keys", {"key": envelope.idempotency_key})
    if not saved:
        return None
    if saved[0]["expires_at"] <= now:
        await tx.delete("idempotency_keys", {"key": envelope.idempotency_key})
        return None
    if not hmac.compare_digest(bytes(saved[0]["request_hash"]), request_hash(envelope)):
        raise AppError(
            409, "IDEMPOTENCY_CONFLICT",
            "This Idempotency-Key was already used for a different request.",
            "error.idempotency.conflict",
        )
    return saved[0]


async def save(tx: Tx, envelope: CommandEnvelope, status: int, body: Any, now: datetime) -> None:
    await tx.insert(
        "idempotency_keys", key=envelope.idempotency_key, request_hash=request_hash(envelope),
        response_status=status, response_json=body, expires_at=now + RETENTION,
    )
