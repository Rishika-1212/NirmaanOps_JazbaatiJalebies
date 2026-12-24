"""Ports the integration architect wires to SQLAlchemy and the command layer.

All I/O ports are async. Every lookup takes ``org_id`` explicitly so a tenant
filter cannot be forgotten. The AI adapter receives none of these ports.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol, runtime_checkable

from app.conversation.dtos import (
    CommandEnvelope,
    CommandOutcome,
    CommandPayload,
    DestinationRef,
    MaterialRef,
    PartDraft,
    PendingAction,
    PendingActionStatus,
    Principal,
    RuleViolation,
    SessionSnapshot,
    SiteRef,
    TaskRef,
    VendorRef,
)


class ConcurrentUpdateError(Exception):
    """The stored revision or status moved on; reload before deciding again."""


@runtime_checkable
class ClockPort(Protocol):
    def now(self) -> datetime:
        """Return the current time as a timezone-aware UTC datetime."""
        ...


@runtime_checkable
class SessionStorePort(Protocol):
    async def get(self, *, org_id: str, session_id: str) -> SessionSnapshot | None: ...

    async def create(self, session: SessionSnapshot) -> None: ...

    async def save(self, session: SessionSnapshot, *, expected_revision: int) -> None:
        """Compare-and-swap on ``revision``; raise ``ConcurrentUpdateError`` if stale."""
        ...


@runtime_checkable
class PendingActionStorePort(Protocol):
    """Payload, version and hash are write-once. Only lifecycle fields change."""

    async def get(self, *, org_id: str, action_id: str) -> PendingAction | None: ...

    async def create(self, action: PendingAction) -> None:
        """Insert version 1. A session may hold at most one ``ACTIVE`` action."""
        ...

    async def supersede(self, *, previous_action_id: str, replacement: PendingAction) -> None:
        """In one transaction, mark the old version SUPERSEDED and insert the new.

        Raise ``ConcurrentUpdateError`` if the previous version is not ACTIVE.
        """
        ...

    async def mark_readback_done(
        self, *, org_id: str, action_id: str, done_at: datetime, expires_at: datetime
    ) -> bool:
        """Set both fields only if ``readback_done_at`` is still null.

        Return whether this call set them, so replaying the read-back event
        cannot keep extending the confirmation window.
        """
        ...

    async def close(
        self, *, org_id: str, action_id: str, version: int, status: PendingActionStatus
    ) -> bool:
        """Atomically move ACTIVE to ``status``; return False if it was not ACTIVE.

        Two simultaneous confirmations both call this with CONSUMED and exactly
        one receives True.
        """
        ...


@runtime_checkable
class MasterDataPort(Protocol):
    """Read-only lookups. Return every plausible match; never pick one silently.

    ``text`` is either an exact ID (sent by a tapped choice; must return that one
    row) or a short spoken phrase that may surround the name, such as "Sharma
    Traders se aaya". Return an empty tuple when nothing is named.
    """

    async def find_materials(
        self, *, org_id: str, site_id: str, text: str
    ) -> tuple[MaterialRef, ...]: ...

    async def find_vendors(
        self, *, org_id: str, site_id: str, text: str
    ) -> tuple[VendorRef, ...]: ...

    async def find_destinations(
        self, *, org_id: str, site_id: str, text: str
    ) -> tuple[DestinationRef, ...]: ...

    async def find_tasks(
        self, *, org_id: str, site_id: str, text: str, on: date | None = None
    ) -> tuple[TaskRef, ...]: ...

    async def find_sites(self, *, org_id: str, text: str) -> tuple[SiteRef, ...]: ...

    async def materials_with_pack(
        self, *, org_id: str, site_id: str, pack_size: str, pack_unit: str
    ) -> tuple[MaterialRef, ...]:
        """Active site materials sold in this pack.

        Lets policy infer cement from "40 kg ki bori" only if one result exists.
        """
        ...


@runtime_checkable
class PermissionPort(Protocol):
    async def may_execute(self, *, principal: Principal, payload: CommandPayload) -> bool:
        """Check current permission for every part, not the one cached at login."""
        ...


@runtime_checkable
class RuleCheckPort(Protocol):
    async def violations(
        self, *, principal: Principal, payload: CommandPayload
    ) -> tuple[RuleViolation, ...]: ...


@runtime_checkable
class DraftInboxPort(Protocol):
    async def leave_for_pm(
        self, *, principal: Principal, site_id: str, session_id: str, drafts: tuple[PartDraft, ...]
    ) -> None:
        """Store an unconfirmed, incomplete note for the PM. It is not a record."""
        ...


@runtime_checkable
class CommandExecutorPort(Protocol):
    async def execute(self, envelope: CommandEnvelope) -> CommandOutcome:
        """Write every part or none, once per ``idempotency_key``.

        Return ``UNKNOWN`` when the reply is lost. Never report it as REJECTED.
        """
        ...

    async def lookup(self, *, org_id: str, idempotency_key: str) -> CommandOutcome | None:
        """Resolve an unknown outcome. ``None`` means no such command was written."""
        ...
