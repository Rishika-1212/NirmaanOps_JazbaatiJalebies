"""In-memory ports that honour the contracts in ``app.conversation.ports``."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, TypeVar

from app.conversation.dtos import (
    CommandEnvelope,
    CommandOutcome,
    CommandPayload,
    ConversationSettings,
    DestinationRef,
    Language,
    MaterialRef,
    OutcomeStatus,
    PackOption,
    PartDraft,
    PendingAction,
    PendingActionStatus,
    Principal,
    Role,
    RuleViolation,
    SessionSnapshot,
    SiteRef,
    TaskRef,
    UnitCode,
    VendorRef,
)
from app.conversation.manager import ActionView, ConversationManager, TurnReply
from app.conversation.normaliser import canonical_text
from app.conversation.ports import ConcurrentUpdateError
from app.infrastructure.ai.ports import (
    AIUnavailableError,
    ExtractionPort,
    ExtractionRequest,
    ExtractionResult,
)
from app.infrastructure.ai.schemas import NOT_SEEN, FieldSeen, TurnCandidate, TurnPart

T = TypeVar("T")
START = datetime(2026, 1, 5, 4, 30, tzinfo=UTC)  # 10:00 in India


class Clock:
    def __init__(self) -> None:
        self.time = START

    def now(self) -> datetime:
        return self.time

    def advance(self, seconds: float) -> None:
        self.time += timedelta(seconds=seconds)


class Sessions:
    """Stores JSON, so every test also covers a database round trip."""

    def __init__(self) -> None:
        self.rows: dict[str, str] = {}

    async def get(self, *, org_id: str, session_id: str) -> SessionSnapshot | None:
        await asyncio.sleep(0)  # let concurrent requests interleave
        raw = self.rows.get(session_id)
        row = SessionSnapshot.model_validate_json(raw) if raw else None
        return row if row and row.org_id == org_id else None

    async def create(self, session: SessionSnapshot) -> None:
        self.rows[session.session_id] = session.model_dump_json()

    async def save(self, session: SessionSnapshot, *, expected_revision: int) -> None:
        current = SessionSnapshot.model_validate_json(self.rows[session.session_id])
        if current.revision != expected_revision:
            raise ConcurrentUpdateError
        self.rows[session.session_id] = session.model_dump_json()


class Actions:
    def __init__(self) -> None:
        self.rows: dict[str, str] = {}

    def read(self, action_id: str) -> PendingAction:
        return PendingAction.model_validate_json(self.rows[action_id])

    def _write(self, action: PendingAction, **changes: Any) -> None:
        self.rows[action.action_id] = action.model_copy(update=changes).model_dump_json()

    async def get(self, *, org_id: str, action_id: str) -> PendingAction | None:
        row = self.read(action_id) if action_id in self.rows else None
        return row if row and row.org_id == org_id else None

    async def create(self, action: PendingAction) -> None:
        self._write(action)

    async def supersede(self, *, previous_action_id: str, replacement: PendingAction) -> None:
        previous = self.read(previous_action_id)
        if previous.status is not PendingActionStatus.ACTIVE:
            raise ConcurrentUpdateError
        self._write(previous, status=PendingActionStatus.SUPERSEDED)
        self._write(replacement)

    async def mark_readback_done(
        self, *, org_id: str, action_id: str, done_at: datetime, expires_at: datetime
    ) -> bool:
        action = self.read(action_id)
        if action.readback_done_at is not None:
            return False
        self._write(action, readback_done_at=done_at, expires_at=expires_at)
        return True

    async def close(
        self, *, org_id: str, action_id: str, version: int, status: PendingActionStatus
    ) -> bool:
        action = self.read(action_id)
        if action.status is not PendingActionStatus.ACTIVE or action.version != version:
            return False
        self._write(action, status=status)
        return True


def _pack(*sizes: int) -> tuple[PackOption, ...]:
    return tuple(PackOption(size=Decimal(size), unit=UnitCode.KG) for size in sizes)


CEMENT = MaterialRef(
    material_id="mat-cement", name="Cement", base_unit=UnitCode.KG, packs=_pack(50, 40)
)
PUTTY = MaterialRef(
    material_id="mat-putty", name="Wall Putty", base_unit=UnitCode.KG, packs=_pack(40)
)
SAND = MaterialRef(material_id="mat-sand", name="Sand", base_unit=UnitCode.CFT)
STEEL = MaterialRef(material_id="mat-steel", name="Steel", base_unit=UnitCode.KG)


class Master:
    def __init__(self, materials: Iterable[MaterialRef] = (CEMENT, SAND, STEEL)) -> None:
        self.materials = tuple(materials)
        self.vendors = (
            VendorRef(vendor_id="ven-demo", name="Shree Demo Traders"),
            VendorRef(vendor_id="ven-a", name="Gupta Traders"),
            VendorRef(vendor_id="ven-b", name="Gupta Steel"),
        )
        self.tasks = (TaskRef(task_id="task-col", name="Column Casting"),)
        self.places = (DestinationRef(destination_id="dst-a", name="Tower A"),)
        self.sites = (SiteRef(site_id="site-1", name="Demo Site"),)

    @staticmethod
    def _match(rows: tuple[T, ...], key: str, text: str) -> tuple[T, ...]:
        exact = tuple(r for r in rows if getattr(r, key) == text)
        if exact:
            return exact
        plain = canonical_text(text)
        names = {id(r): canonical_text(r.name) for r in rows}  # type: ignore[attr-defined]
        named = tuple(r for r in rows if names[id(r)] in plain)
        if named:
            return named
        return tuple(r for r in rows if plain and set(plain.split()) & set(names[id(r)].split()))

    async def find_materials(
        self, *, org_id: str, site_id: str, text: str
    ) -> tuple[MaterialRef, ...]:
        return self._match(self.materials, "material_id", text)

    async def find_vendors(self, *, org_id: str, site_id: str, text: str) -> tuple[VendorRef, ...]:
        return self._match(self.vendors, "vendor_id", text)

    async def find_destinations(
        self, *, org_id: str, site_id: str, text: str
    ) -> tuple[DestinationRef, ...]:
        return self._match(self.places, "destination_id", text)

    async def find_tasks(
        self, *, org_id: str, site_id: str, text: str, on: date | None = None
    ) -> tuple[TaskRef, ...]:
        return self._match(self.tasks, "task_id", text)

    async def find_sites(self, *, org_id: str, text: str) -> tuple[SiteRef, ...]:
        return self._match(self.sites, "site_id", text)

    async def materials_with_pack(
        self, *, org_id: str, site_id: str, pack_size: str, pack_unit: str
    ) -> tuple[MaterialRef, ...]:
        return tuple(m for m in self.materials if any(str(p.size) == pack_size for p in m.packs))


class Gate:
    """Permission and rule ports with switches."""

    def __init__(self) -> None:
        self.allowed = True
        self.broken_rules: tuple[RuleViolation, ...] = ()

    async def may_execute(self, *, principal: Principal, payload: CommandPayload) -> bool:
        return self.allowed

    async def violations(
        self, *, principal: Principal, payload: CommandPayload
    ) -> tuple[RuleViolation, ...]:
        return self.broken_rules


class Executor:
    """``mode``: commit, reject, lose_reply (written) or lose_request (not written)."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.mode = "commit"
        self.calls = 0
        self.written: dict[str, CommandEnvelope] = {}

    def _committed(self, key: str) -> CommandOutcome:
        return CommandOutcome(
            status=OutcomeStatus.COMMITTED, record_ids=(f"rec-{key}",), observed_at=self.clock.now()
        )

    async def execute(self, envelope: CommandEnvelope) -> CommandOutcome:
        self.calls += 1
        await asyncio.sleep(0)
        if self.mode == "lose_request":
            raise ConnectionError
        if self.mode == "reject":
            return CommandOutcome(
                status=OutcomeStatus.REJECTED, error_code="DB", observed_at=self.clock.now()
            )
        self.written.setdefault(envelope.idempotency_key, envelope)
        if self.mode == "lose_reply":
            raise TimeoutError
        return self._committed(envelope.idempotency_key)

    async def lookup(self, *, org_id: str, idempotency_key: str) -> CommandOutcome | None:
        return self._committed(idempotency_key) if idempotency_key in self.written else None


class DraftInbox:
    def __init__(self) -> None:
        self.left: list[tuple[PartDraft, ...]] = []

    async def leave_for_pm(
        self, *, principal: Principal, site_id: str, session_id: str, drafts: tuple[PartDraft, ...]
    ) -> None:
        self.left.append(drafts)


def seen(text: str, value: str | None = None) -> FieldSeen:
    return FieldSeen(value=value or text, text_seen=text, legible=True)


def turn_part(kind: str, clause: str, **fields: FieldSeen) -> TurnPart:
    names = ("material", "count", "vendor", "destination", "task", "date")
    return TurnPart.model_validate(
        {"kind": kind, "clause": clause, **dict.fromkeys(names, NOT_SEEN), **fields}
    )


def turn(
    transcript: str, *parts: TurnPart, clear: bool = True, intent: str = "RECORD"
) -> TurnCandidate:
    return TurnCandidate.model_validate(
        {"transcript": transcript, "speech_clear": clear, "intent": intent, "parts": parts}
    )


class ScriptedExtractor:
    """Returns whatever a test says the model returned."""

    def __init__(self) -> None:
        self.next: TurnCandidate | None = None
        self.calls = 0

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        self.calls += 1
        if self.next is None:
            raise AIUnavailableError("scripted outage")
        return ExtractionResult(
            candidate=self.next,
            provider="scripted",
            model_id="scripted",
            prompt_version="turn/1",
            input_sha256=request.content_sha256,
            latency_ms=1,
            attempts=1,
        )


SUPERVISOR = Principal(org_id="org-1", user_id="user-1", role=Role.SUPERVISOR, site_id="site-1")


class World:
    """One wired manager with one started session."""

    def __init__(
        self,
        *,
        extractor: ExtractionPort | None = None,
        master: Master | None = None,
        language: Language = Language.HI_LATN,
    ) -> None:
        self.clock = Clock()
        self.sessions = Sessions()
        self.actions = Actions()
        self.gate = Gate()
        self.executor = Executor(self.clock)
        self.inbox = DraftInbox()
        self.ai = ScriptedExtractor()
        self.language = language
        self.user = SUPERVISOR
        self.session_id = ""
        counter = iter(range(1, 10_000))
        self.manager = ConversationManager(
            settings=ConversationSettings(confirm_ttl_seconds=90, clarify_ttl_seconds=120),
            clock=self.clock,
            sessions=self.sessions,
            actions=self.actions,
            master=master or Master(),
            permissions=self.gate,
            rules=self.gate,
            executor=self.executor,
            drafts=self.inbox,
            extractor=extractor or self.ai,
            new_id=lambda: f"id-{next(counter)}",
        )

    async def start(self) -> World:
        reply = await self.manager.start(self.user, site_id="site-1", language=self.language)
        self.session_id = reply.session_id
        return self

    async def say(self, text: str) -> TurnReply:
        self.clock.advance(1)
        return await self.manager.hear_text(self.user, self.session_id, text)

    async def note(self, transcript: str, *parts: TurnPart, **options: Any) -> TurnReply:
        self.ai.next = turn(transcript, *parts, **options)
        return await self.say(transcript)

    async def cement_note(self) -> TurnReply:
        clause = "Shree Demo Traders se 40 bori cement 50 kg wali aayi"
        return await self.note(
            clause,
            turn_part(
                "RECORD_RECEIPT", clause, material=seen("cement"), vendor=seen("Shree Demo Traders")
            ),
        )

    async def finish_readback(self, view: ActionView | None) -> bool:
        assert view is not None
        self.clock.advance(4)
        return await self.manager.readback_complete(
            self.user,
            self.session_id,
            action_id=view.action_id,
            version=view.version,
            payload_hash=view.payload_hash,
        )

    async def ready(self) -> ActionView:
        """A cement receipt, read back in full and waiting for a yes."""
        reply = await self.cement_note()
        assert await self.finish_readback(reply.action)
        assert reply.action is not None
        return reply.action

    async def tap(self, view: ActionView, **changes: Any) -> TurnReply:
        self.clock.advance(1)
        echoed: dict[str, Any] = {
            "action_id": view.action_id,
            "version": view.version,
            "payload_hash": view.payload_hash,
        }
        return await self.manager.tap_confirm(self.user, self.session_id, **(echoed | changes))
