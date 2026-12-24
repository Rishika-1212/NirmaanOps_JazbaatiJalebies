"""Strict shapes for everything a model may return.

``extra="forbid"`` everywhere. Numbers stay strings copied from the source: the
model reports what it saw or heard, and deterministic code decides what it means.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "ai-extraction/1"


class AIModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FieldSeen(AIModel):
    """``text_seen`` is verbatim; ``value`` is the same content, tidied."""

    value: str | None = Field(max_length=300)
    text_seen: str | None = Field(max_length=300)
    legible: bool


NOT_SEEN = FieldSeen(value=None, text_seen=None, legible=False)


# -- Spoken turn -------------------------------------------------------------


class TurnIntent(StrEnum):
    RECORD = "RECORD"
    QUESTION = "QUESTION"
    OTHER = "OTHER"


class TurnPartKind(StrEnum):
    RECORD_RECEIPT = "RECORD_RECEIPT"
    RECORD_ISSUE = "RECORD_ISSUE"
    RECORD_ATTENDANCE = "RECORD_ATTENDANCE"
    RECORD_PROGRESS = "RECORD_PROGRESS"
    RECORD_COUNT = "RECORD_COUNT"


class TurnPart(AIModel):
    """One site fact. ``clause`` must be copied exactly from the transcript."""

    kind: TurnPartKind
    clause: str = Field(min_length=1, max_length=1000)
    material: FieldSeen
    count: FieldSeen
    vendor: FieldSeen
    destination: FieldSeen
    task: FieldSeen
    date: FieldSeen


class TurnCandidate(AIModel):
    transcript: str = Field(max_length=2000)
    speech_clear: bool
    intent: TurnIntent
    parts: tuple[TurnPart, ...] = Field(max_length=8)


# -- Challan or bill ---------------------------------------------------------


class DocumentType(StrEnum):
    CHALLAN = "CHALLAN"
    BILL = "BILL"
    OTHER = "OTHER"


class DocumentLine(AIModel):
    description: FieldSeen
    quantity: FieldSeen
    unit: FieldSeen
    rate: FieldSeen
    amount: FieldSeen


class DocumentCandidate(AIModel):
    document_type: DocumentType
    vendor_name: FieldSeen
    vendor_gstin: FieldSeen
    document_number: FieldSeen
    document_date: FieldSeen
    po_number: FieldSeen
    vehicle_number: FieldSeen
    lines: tuple[DocumentLine, ...] = Field(max_length=60)
    total_amount: FieldSeen
    other_text: tuple[str, ...] = Field(max_length=20)


# -- Organizer twist ---------------------------------------------------------


class EntityType(StrEnum):
    MATERIAL = "MATERIAL"
    VENDOR = "VENDOR"
    SITE = "SITE"
    TASK = "TASK"
    DESTINATION = "DESTINATION"
    UNSCOPED = "UNSCOPED"


class EntityMention(AIModel):
    """``UNSCOPED`` means the text names nothing specific, so the rule is general."""

    type: EntityType
    text_seen: str | None = Field(max_length=200)


class SiteAction(StrEnum):
    RECEIPT = "RECEIPT"
    ISSUE = "ISSUE"
    ATTENDANCE = "ATTENDANCE"
    PROGRESS = "PROGRESS"
    COUNT = "COUNT"
    PURCHASE_ORDER = "PURCHASE_ORDER"


class LimitMetric(StrEnum):
    MAX_PER_ENTRY = "MAX_PER_ENTRY"
    MAX_PER_DAY = "MAX_PER_DAY"
    MIN_STOCK = "MIN_STOCK"
    MAX_STOCK = "MAX_STOCK"


class ProofType(StrEnum):
    PHOTO = "PHOTO"
    CHALLAN = "CHALLAN"
    SIGNATURE = "SIGNATURE"
    SECOND_COUNT = "SECOND_COUNT"


class TwistRole(StrEnum):
    SUPERVISOR = "SUPERVISOR"
    STOREKEEPER = "STOREKEEPER"
    PROJECT_MANAGER = "PROJECT_MANAGER"
    ACCOUNTANT = "ACCOUNTANT"
    OWNER = "OWNER"


class _Primitive(AIModel):
    clause: str = Field(min_length=1, max_length=1000)
    subject: EntityMention
    starts_on: FieldSeen
    ends_on: FieldSeen


class SetLimit(_Primitive):
    primitive: Literal["SET_LIMIT"]
    metric: LimitMetric
    amount: FieldSeen


class RequireApproval(_Primitive):
    primitive: Literal["REQUIRE_APPROVAL"]
    action: SiteAction
    approver: TwistRole
    above: FieldSeen


class RequireProof(_Primitive):
    primitive: Literal["REQUIRE_PROOF"]
    action: SiteAction
    proof: ProofType


class BlockAction(_Primitive):
    primitive: Literal["BLOCK_ACTION"]
    action: SiteAction


class MarkUnavailable(_Primitive):
    primitive: Literal["MARK_UNAVAILABLE"]


class AllowSubstitute(_Primitive):
    primitive: Literal["ALLOW_SUBSTITUTE"]
    substitute: EntityMention


class NotifyRole(_Primitive):
    primitive: Literal["NOTIFY_ROLE"]
    action: SiteAction
    role: TwistRole


TwistPrimitive = Annotated[
    SetLimit
    | RequireApproval
    | RequireProof
    | BlockAction
    | MarkUnavailable
    | AllowSubstitute
    | NotifyRole,
    Field(discriminator="primitive"),
]


class TwistPrimitiveBatch(AIModel):
    """``unmapped`` holds any instruction the seven primitives cannot express."""

    source_text: str = Field(max_length=4000)
    primitives: tuple[TwistPrimitive, ...] = Field(max_length=20)
    unmapped: tuple[str, ...] = Field(max_length=20)


Candidate = TurnCandidate | DocumentCandidate | TwistPrimitiveBatch


# -- Wire schema -------------------------------------------------------------

_WIRE_KEYWORDS = frozenset(
    {
        "type", "title", "description", "properties", "required", "additionalProperties",
        "enum", "format", "minimum", "maximum", "items", "prefixItems", "minItems", "maxItems",
        "anyOf",
    }
)  # fmt: skip


def wire_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON Schema limited to keywords the provider documents.

    ``$ref`` is inlined, ``const`` becomes a one-value ``enum`` and ``oneOf``
    becomes ``anyOf``. Dropped constraints are still enforced by Pydantic.
    """
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def convert(node: Any) -> Any:
        if isinstance(node, list):
            return [convert(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return convert(definitions[node["$ref"].rsplit("/", 1)[-1]])
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key == "const":
                out["enum"] = [value]
            elif key == "oneOf":
                out["anyOf"] = convert(value)
            elif key == "properties":
                out[key] = {name: convert(item) for name, item in value.items()}
            elif key in _WIRE_KEYWORDS and key != "title":
                out[key] = convert(value)
        return out

    converted: dict[str, Any] = convert(schema)
    return converted
