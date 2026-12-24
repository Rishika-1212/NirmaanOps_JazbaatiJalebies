"""One-time codes that confirm a handover in person."""

from __future__ import annotations

import hmac
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

TTL = timedelta(minutes=10)
MAX_ATTEMPTS = 5


@dataclass(frozen=True, slots=True)
class Handshake:
    code_hash: bytes
    expires_at: datetime
    attempts: int = 0
    status: str = "PENDING"  # PENDING | VERIFIED | EXPIRED | BLOCKED


def verify(state: Handshake, code_hash: bytes, now: datetime) -> tuple[Handshake, str]:
    """Return the new state and OK, WRONG_CODE, EXPIRED, BLOCKED or ALREADY_USED."""
    if state.status == "VERIFIED":
        return state, "ALREADY_USED"
    if state.status == "BLOCKED":
        return state, "BLOCKED"
    if state.status == "EXPIRED" or now >= state.expires_at:
        return replace(state, status="EXPIRED"), "EXPIRED"
    if hmac.compare_digest(state.code_hash, code_hash):
        return replace(state, status="VERIFIED"), "OK"
    attempts = state.attempts + 1
    blocked = attempts >= MAX_ATTEMPTS
    return (
        replace(state, attempts=attempts, status="BLOCKED" if blocked else "PENDING"),
        "BLOCKED" if blocked else "WRONG_CODE",
    )
