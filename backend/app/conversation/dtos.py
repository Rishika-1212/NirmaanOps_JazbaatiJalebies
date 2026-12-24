"""Typed, immutable data shapes for the conversation layer.

Nothing here imports SQLAlchemy, FastAPI or an AI SDK. Quantities are always
``Decimal``; floats are rejected so a payload hash can never depend on binary
rounding.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Any, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    model_validator,
)

from app.conversation.states import ConversationState

PAYLOAD_SCHEMA_VERSION = "conversation-payload/1"
PENDING_ACTION_CREATION_TTL_SECONDS = 300
MAX_CHOICES = 3


def _reject_inexact(value: Any) -> Any:
    if isinstance(value, bool | float):
        raise ValueError("quantities must be Decimal, int or numeric string, never float")
    return value


ExactDecimal = Annotated[Decimal, BeforeValidator(_reject_inexact), Field(allow_inf_nan=False)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


def canonical_decimal(value: Decimal) -> str:
    """Plain notation with no trailing zeros: 40, 40.0 and 4E+1 are all ``40``."""
    if value == 0:
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


class StrictModel(BaseModel):
    """Frozen, closed base: unknown keys are an error, not a silent drop."""

    model_config = ConfigDict(extra="forbid", frozen=True)


# --------------------------------------------------------------------------
# Vocabulary
# --------------------------------------------------------------------------


class Language(StrEnum):
    MR = "mr"
    HI = "hi"
    HI_LATN = "hi-Latn"
    EN = "en"


class Role(StrEnum):
    SUPERVISOR = "SUPERVISOR"
    STOREKEEPER = "STOREKEEPER"
    PROJECT_MANAGER = "PROJECT_MANAGER"
    ACCOUNTANT = "ACCOUNTANT"
    OWNER = "OWNER"


class UnitCode(StrEnum):
    BAG = "BAG"
    KG = "KG"
    QUINTAL = "QUINTAL"
    TONNE = "TONNE"
    BRASS = "BRASS"
    CFT = "CFT"
    CUM = "CUM"
    SQFT = "SQFT"
    SQM = "SQM"
    RFT = "RFT"
    METRE = "METRE"
    MM = "MM"
    LITRE = "LITRE"
    NOS = "NOS"
    TRIP = "TRIP"
    PERSON = "PERSON"
    DAY = "DAY"
    HOUR = "HOUR"


class BrassBasis(StrEnum):
    """One brass is 100 cubic feet of loose material OR 100 square feet of finish."""

    CFT = "CFT"
    SQFT = "SQFT"


class SlotName(StrEnum):
    MATERIAL = "material"
    COUNT = "count"
    UNIT = "unit"
    PACK_SIZE = "pack_size"
    VENDOR = "vendor"
    DESTINATION = "destination"
    TASK = "task"
    DATE = "date"


CLARIFICATION_ORDER: tuple[SlotName, ...] = (
    SlotName.MATERIAL,
    SlotName.COUNT,
    SlotName.UNIT,
    SlotName.PACK_SIZE,
    SlotName.VENDOR,
    SlotName.DESTINATION,
    SlotName.TASK,
    SlotName.DATE,
)


class SlotProvenance(StrEnum):
    SPOKEN = "SPOKEN"
    TAPPED = "TAPPED"
    CONTEXT = "CONTEXT"
    INFERRED = "INFERRED"
    EXTRACTED = "EXTRACTED"
    MISSING = "MISSING"


class CommandKind(StrEnum):
    RECORD_RECEIPT = "RECORD_RECEIPT"
    RECORD_ISSUE = "RECORD_ISSUE"
    RECORD_ATTENDANCE = "RECORD_ATTENDANCE"
    RECORD_PROGRESS = "RECORD_PROGRESS"
    RECORD_COUNT = "RECORD_COUNT"
    RECORD_BUNDLE = "RECORD_BUNDLE"


class PendingActionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    CONSUMED = "CONSUMED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class ConfirmationMethod(StrEnum):
    VOICE = "VOICE"
    TAP = "TAP"


class OutcomeStatus(StrEnum):
    """``UNKNOWN`` means the reply was lost. It is neither success nor failure."""

    COMMITTED = "COMMITTED"
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------


class ConversationSettings(StrictModel):
    """TTLs come from the environment; a missing value stops start-up."""

    confirm_ttl_seconds: int = Field(gt=0, le=3600)
    clarify_ttl_seconds: int = Field(gt=0, le=3600)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Self:
        names = {
            "confirm_ttl_seconds": "CONFIRM_TTL_SECONDS",
            "clarify_ttl_seconds": "CLARIFY_TTL_SECONDS",
        }
        missing = [name for name in names.values() if not env.get(name, "").strip()]
        if missing:
            raise ValueError(f"missing required configuration: {', '.join(missing)}")
        return cls.model_validate({field: env[name].strip() for field, name in names.items()})


# --------------------------------------------------------------------------
# Actor and master data
# --------------------------------------------------------------------------


class Principal(StrictModel):
    org_id: Identifier
    user_id: Identifier
    role: Role
    site_id: Identifier | None = None


class PackOption(StrictModel):
    size: ExactDecimal = Field(gt=0)
    unit: UnitCode


class MaterialRef(StrictModel):
    material_id: Identifier
    name: Identifier
    base_unit: UnitCode
    packs: tuple[PackOption, ...] = ()


class VendorRef(StrictModel):
    vendor_id: Identifier
    name: Identifier


class SiteRef(StrictModel):
    site_id: Identifier
    name: Identifier


class DestinationRef(StrictModel):
    destination_id: Identifier
    name: Identifier


class TaskRef(StrictModel):
    task_id: Identifier
    name: Identifier


# --------------------------------------------------------------------------
# Slots, clarification and command payload
# --------------------------------------------------------------------------

# The guard sits on the whole union: left alone, Pydantic would read a float as a
# Unix timestamp and turn a quantity into a date.
ScalarValue = Annotated[ExactDecimal | date | str, BeforeValidator(_reject_inexact)]


def _tag(value: Any) -> Any:
    """Mark the type, so 40 and "40" stay distinct in storage and in the hash."""
    if isinstance(value, Decimal):
        return {"$decimal": canonical_decimal(value)}
    if isinstance(value, date):
        return {"$date": value.isoformat()}
    return value


def _untag(value: Any) -> Any:
    if isinstance(value, Mapping) and len(value) == 1:
        tag, raw = next(iter(value.items()))
        if tag == "$decimal" and isinstance(raw, str):
            return Decimal(raw)
        if tag == "$date" and isinstance(raw, str):
            return date.fromisoformat(raw)
    return value


def _untag_fields(fields: Any) -> Any:
    if not isinstance(fields, Mapping):
        return fields
    return {key: _untag(value) for key, value in fields.items()}


# Same lossless tagging for a single value, used by session slots.
StoredScalar = Annotated[ScalarValue | None, BeforeValidator(_untag), PlainSerializer(_tag)]


# JSON output is type-tagged, so a payload reloaded from a JSONB column hashes to
# exactly the value that was confirmed.
FrozenFields = Annotated[
    Mapping[str, ScalarValue | None],
    BeforeValidator(_untag_fields),
    AfterValidator(lambda fields: MappingProxyType(dict(fields))),
    PlainSerializer(lambda fields: {key: _tag(value) for key, value in fields.items()}),
]


class Slot(StrictModel):
    """One field plus where it came from. A missing slot may not carry a value."""

    name: SlotName
    value: StoredScalar = None
    label: str | None = Field(default=None, max_length=200)
    provenance: SlotProvenance

    @model_validator(mode="after")
    def _value_matches_provenance(self) -> Self:
        if (self.provenance is SlotProvenance.MISSING) != (self.value is None):
            raise ValueError("a slot is MISSING if and only if it has no value")
        return self


class Choice(StrictModel):
    value: Identifier
    label: Identifier
    icon: str | None = Field(default=None, max_length=64)


class Clarification(StrictModel):
    part_index: int = Field(default=0, ge=0)
    slot: SlotName
    phrase_key: Identifier
    choices: tuple[Choice, ...] = Field(default=(), max_length=MAX_CHOICES)
    use_keypad: bool = False


class WorkerCount(StrictModel):
    trade: Identifier
    count: ExactDecimal | None


class PartDraft(StrictModel):
    """One part still being filled in. It is never executed; a payload is."""

    kind: CommandKind
    clause: str = Field(max_length=2000)
    slots: tuple[Slot, ...] = ()
    workers: tuple[WorkerCount, ...] = ()
    material_hint: str | None = None
    brass_basis: BrassBasis | None = None
    count_candidates: tuple[ExactDecimal, ...] = ()

    def slot(self, name: SlotName) -> Slot | None:
        return next((slot for slot in self.slots if slot.name is name), None)

    def value(self, name: SlotName) -> Any:
        slot = self.slot(name)
        return slot.value if slot else None

    def with_slot(self, new: Slot) -> PartDraft:
        kept = tuple(slot for slot in self.slots if slot.name is not new.name)
        return self.model_copy(update={"slots": (*kept, new)})


class CommandPart(StrictModel):
    """One atomic site fact. ``fields`` holds already-resolved IDs and values."""

    kind: CommandKind
    fields: FrozenFields

    @model_validator(mode="after")
    def _is_atomic(self) -> Self:
        if self.kind is CommandKind.RECORD_BUNDLE:
            raise ValueError("a bundle cannot contain another bundle")
        if not self.fields:
            raise ValueError("a command part needs at least one field")
        return self


class CommandPayload(StrictModel):
    """Everything one confirmation covers. Several parts share a single hash."""

    schema_version: str = PAYLOAD_SCHEMA_VERSION
    kind: CommandKind
    site_id: Identifier
    parts: tuple[CommandPart, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _kind_matches_parts(self) -> Self:
        if self.kind is CommandKind.RECORD_BUNDLE:
            if len(self.parts) < 2:
                raise ValueError("RECORD_BUNDLE needs at least two parts")
        elif len(self.parts) != 1 or self.parts[0].kind is not self.kind:
            raise ValueError("a single command must have exactly one part of the same kind")
        return self


def _canonical(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return {name: _canonical(getattr(value, name)) for name in type(value).model_fields}
    if isinstance(value, Mapping):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_canonical(item) for item in value]
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, Decimal | date):
        return _tag(value)
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if value is None or isinstance(value, int):
        return value
    raise TypeError(f"cannot canonicalise {type(value).__name__}")


def compute_payload_hash(payload: CommandPayload) -> str:
    """SHA-256 over canonical JSON; part order matters because it is read back."""
    encoded = json.dumps(
        _canonical(payload), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class PendingAction(StrictModel):
    """A frozen proposal. Corrections create a new version, never edit this one."""

    action_id: Identifier
    session_id: Identifier
    org_id: Identifier
    user_id: Identifier
    version: int = Field(ge=1)
    supersedes_action_id: Identifier | None = None
    payload: CommandPayload
    payload_hash: Sha256Hex
    status: PendingActionStatus = PendingActionStatus.ACTIVE
    created_at: AwareDatetime
    expires_at: AwareDatetime
    readback_done_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        if self.payload_hash != compute_payload_hash(self.payload):
            raise ValueError("payload_hash does not match payload")
        if self.expires_at <= self.created_at:
            raise ValueError("expires_at must be after created_at")
        if self.readback_done_at is not None and self.readback_done_at < self.created_at:
            raise ValueError("readback cannot finish before the action exists")
        if (self.version == 1) != (self.supersedes_action_id is None):
            raise ValueError("version 1 supersedes nothing; every later version must")
        return self


class Confirmation(StrictModel):
    """What the client claims was confirmed. Every field is re-checked server-side."""

    action_id: Identifier
    version: int = Field(ge=1)
    payload_hash: Sha256Hex
    method: ConfirmationMethod
    utterance: str | None = Field(default=None, max_length=500)
    confirmed_at: AwareDatetime

    @model_validator(mode="after")
    def _voice_has_words(self) -> Self:
        if self.method is ConfirmationMethod.VOICE and not (self.utterance or "").strip():
            raise ValueError("a voice confirmation needs the transcribed utterance")
        return self


class SessionSnapshot(StrictModel):
    session_id: Identifier
    org_id: Identifier
    user_id: Identifier
    site_id: Identifier | None = None
    language: Language
    state: ConversationState = ConversationState.IDLE
    revision: int = Field(default=0, ge=0)
    active_action_id: Identifier | None = None
    drafts: tuple[PartDraft, ...] = ()
    not_included: tuple[str, ...] = ()
    confirmed_at: AwareDatetime | None = None
    pending_clarification: Clarification | None = None
    clarification_expires_at: AwareDatetime | None = None
    questions_asked: int = Field(default=0, ge=0)
    failed_attempts: int = Field(default=0, ge=0)
    updated_at: AwareDatetime


# --------------------------------------------------------------------------
# Command dispatch
# --------------------------------------------------------------------------


class CommandEnvelope(StrictModel):
    """The only thing that may reach the write side."""

    idempotency_key: Identifier
    action_id: Identifier
    version: int = Field(ge=1)
    principal: Principal
    payload: CommandPayload
    payload_hash: Sha256Hex
    confirmed_at: AwareDatetime

    @model_validator(mode="after")
    def _hash_matches(self) -> Self:
        if self.payload_hash != compute_payload_hash(self.payload):
            raise ValueError("payload_hash does not match payload")
        return self


class CommandOutcome(StrictModel):
    status: OutcomeStatus
    record_ids: tuple[Identifier, ...] = ()
    error_code: str | None = Field(default=None, max_length=64)
    observed_at: AwareDatetime

    @model_validator(mode="after")
    def _evidence_matches_status(self) -> Self:
        if (self.status is OutcomeStatus.COMMITTED) != bool(self.record_ids):
            raise ValueError("COMMITTED requires record_ids, and only COMMITTED may have them")
        if self.status is OutcomeStatus.REJECTED and not self.error_code:
            raise ValueError("REJECTED requires an error_code")
        return self


class RuleViolation(StrictModel):
    code: Identifier
    part_index: int | None = Field(default=None, ge=0)


def new_action_expiry(created_at: datetime) -> datetime:
    """Creation-time expiry (+5 minutes), before any read-back has completed."""
    return created_at + timedelta(seconds=PENDING_ACTION_CREATION_TTL_SECONDS)
