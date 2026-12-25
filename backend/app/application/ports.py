"""Everything the application needs from the outside world, as typed interfaces."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from app.application.principal import Principal

Row = dict[str, Any]
Where = Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Page:
    items: list[Row]
    next_cursor: str | None


class Tx(Protocol):
    """One tenant-bound transaction.

    ``entity`` is a table name. ``where`` keys are column names with an optional suffix:
    ``__in``, ``__ne``, ``__gte``, ``__gt``, ``__lte``, ``__lt``, ``__isnull``, ``__overlap``.
    ``org_id`` is always added, on top of row-level security.
    """

    async def get(self, entity: str, id: UUID, *, lock: bool = False) -> Row | None: ...
    async def find(
        self, entity: str, where: Where | None = None, *, order: str = "created_at",
        desc: bool = False, limit: int | None = None, lock: bool = False,
        skip_locked: bool = False,
    ) -> list[Row]: ...
    async def page(
        self, entity: str, where: Where, *, limit: int, cursor: str | None
    ) -> Page: ...
    async def count(self, entity: str, where: Where | None = None) -> int: ...
    async def totals(
        self, entity: str, sums: Sequence[str], by: Sequence[str] = (), where: Where | None = None
    ) -> list[Row]: ...
    async def insert(self, entity: str, /, **values: Any) -> Row: ...
    async def update(self, entity: str, id: UUID, /, **values: Any) -> Row: ...
    async def delete(self, entity: str, where: Where) -> int: ...
    async def lock_balances(self, pairs: Iterable[tuple[UUID, UUID]]) -> dict[
        tuple[UUID, UUID], Row]: ...
    async def try_lock(self, name: str) -> bool: ...


class Database(Protocol):
    def tenant(self, org_id: UUID) -> AbstractAsyncContextManager[Tx]: ...
    async def org_ids(self) -> list[UUID]: ...
    async def find_user_by_phone(self, phone: str) -> tuple[UUID, UUID] | None: ...


class SecretCodes(Protocol):
    """Codes derived from a server key, so a replayed response can show them without storage."""

    def enrolment(self, org_id: UUID, enrolment_id: UUID) -> str: ...
    def otp(self, handshake_id: UUID) -> str: ...
    def digest(self, value: str) -> bytes: ...


@dataclass(frozen=True, slots=True)
class SniffedFile:
    mime: str
    size: int
    sha256: str
    phash: str | None


class FileStorage(Protocol):
    async def upload_url(self, key: str, mime: str, size: int) -> str: ...
    async def download_url(self, key: str, mime: str) -> str: ...
    async def read(self, key: str) -> bytes | None: ...
    async def delete(self, key: str) -> None: ...
    async def inspect(self, content: bytes) -> SniffedFile: ...


class WhatsAppSender(Protocol):
    async def send_text(self, phone: str, text: str) -> str | None: ...


@dataclass(frozen=True, slots=True)
class WhatsAppMessage:
    message_id: str
    phone: str
    text: str


class WhatsAppGateway(Protocol):
    """Checks and reads what Meta sends to the webhook."""

    @property
    def simulator_enabled(self) -> bool: ...
    def verify_token_ok(self, token: str) -> bool: ...
    def signature_ok(self, raw_body: bytes, header: str | None) -> bool: ...
    def parse(self, body: Any) -> list[WhatsAppMessage]: ...


class TallyBuilder(Protocol):
    def build(self, company: str, vouchers: Sequence[Mapping[str, Any]]) -> bytes: ...
    def parse_response(self, content: bytes) -> dict[str, Any]: ...


class WorkbookParser(Protocol):
    def parse(self, filename: str, content: bytes) -> dict[str, list[dict[str, Any]]]: ...
    def template(self, sheets: Mapping[str, Sequence[str]]) -> bytes: ...


class AnomalyModel(Protocol):
    def is_outlier(self, history: Sequence[Decimal], value: Decimal) -> bool: ...


@dataclass(frozen=True, slots=True)
class TurnInput:
    """What someone said or typed, with the names the model may refer to."""

    text: str
    language: str
    role: str
    now: datetime
    sites: Sequence[Row]
    materials: Sequence[Row]
    tasks: Sequence[Row]
    workers: Sequence[Row]
    vendors: Sequence[Row]
    history: Sequence[Row] = ()


@dataclass(frozen=True, slots=True)
class TurnResult:
    """A reply, and optionally one command to confirm. The model never writes anything itself."""

    reply_text: str
    command: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    needs_clarification: bool = False


@dataclass(frozen=True, slots=True)
class TwistResult:
    mutations: list[dict[str, Any]]
    needs_clarification: bool = False
    question: str | None = None


class ConversationAndAIPort(Protocol):
    """The seam for the AI and voice module.

    To plug one in, set ``AI_ADAPTER=package.module:factory``. The factory takes no arguments and
    returns an object with these methods. Whatever it returns is checked like any other input.
    """

    @property
    def mode(self) -> str | None:
        """``live``, ``replay`` (saved answers, shown to people as simulated) or ``None``."""
        ...
    async def transcribe(self, audio: bytes, mime: str, language: str,
                         duration_seconds: float | None = None) -> str: ...
    async def understand(self, turn: TurnInput) -> TurnResult: ...
    async def parse_twist(self, turn: TurnInput) -> TwistResult: ...
    async def extract_document(self, content: bytes, mime: str) -> TurnResult: ...


class AuthService(Protocol):
    @property
    def google_enabled(self) -> bool: ...
    async def enrol(self, *, enrol_code: str, secret: str) -> IssuedSession: ...
    async def login(self, *, phone: str, secret: str) -> IssuedSession: ...
    async def refresh(self, *, refresh_token: str) -> IssuedSession: ...
    async def logout(self, *, refresh_token: str | None) -> None: ...
    async def authenticate(self, access_token: str) -> Principal: ...
    async def google_start(self) -> tuple[str, str]: ...
    async def google_finish(self, *, code: str, state: str) -> IssuedSession: ...
    async def onboard(
        self, *, org_name: str, industry_template: str, payroll_cycle: str,
        voice_lang: str, owner_name: str, owner_phone: str, owner_secret: str,
    ) -> IssuedSession: ...


@dataclass(frozen=True, slots=True)
class IssuedSession:
    principal: Principal
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    refresh_expires_at: datetime


@dataclass(frozen=True, slots=True)
class Services:
    """Adapters handed to every use case."""

    db: Database
    codes: SecretCodes
    files: FileStorage
    whatsapp: WhatsAppSender
    tally: TallyBuilder
    workbooks: WorkbookParser
    anomaly: AnomalyModel
    ai: ConversationAndAIPort
