"""Shared input types and the command envelope."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    create_model,
    model_validator,
)
from pydantic.fields import FieldInfo


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _decimal_from_string(value: Any) -> Any:
    if isinstance(value, Decimal):
        return value
    if not isinstance(value, str):
        raise ValueError('send decimals as strings, for example "2.0"')
    return value


DecimalStr = Annotated[
    Decimal, BeforeValidator(_decimal_from_string),
    PlainSerializer(lambda value: format(value, "f"), return_type=str), Field(allow_inf_nan=False),
]
Qty = Annotated[DecimalStr, Field(gt=0, max_digits=14, decimal_places=3)]
QtyOrZero = Annotated[DecimalStr, Field(ge=0, max_digits=14, decimal_places=3)]
SignedQty = Annotated[DecimalStr, Field(max_digits=14, decimal_places=3)]
Money = Annotated[DecimalStr, Field(ge=0, max_digits=14, decimal_places=2)]
Percent = Annotated[DecimalStr, Field(ge=0, le=100, decimal_places=2)]
Hours = Annotated[DecimalStr, Field(ge=0, le=24, decimal_places=2)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(max_length=2000)]
Unit = Annotated[str, StringConstraints(min_length=1, max_length=30)]
Phone = Annotated[str, StringConstraints(pattern=r"^\+[1-9][0-9]{7,14}$")]
Email = Annotated[str, StringConstraints(
    pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254, to_lower=True
)]
StateCode = Annotated[str, StringConstraints(pattern=r"^[0-9]{2}$")]
Gstin = Annotated[str, StringConstraints(
    pattern=r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$", to_upper=True
)]
Lat = Annotated[DecimalStr, Field(ge=-90, le=90, decimal_places=7)]
Lng = Annotated[DecimalStr, Field(ge=-180, le=180, decimal_places=7)]
Shift = Literal["AM", "PM", "FULL"]
Role = Literal["OWNER", "PROJECT_MANAGER", "ENGINEER", "ACCOUNTANT", "SUPERVISOR", "STOREKEEPER"]
Trigger = Literal["voice", "whatsapp", "web_form", "import", "offline_sync", "system"]


class Patch(Strict):
    """Omitted fields stay unchanged. Null is accepted only where the field allows it."""

    @model_validator(mode="after")
    def _not_empty(self) -> Patch:
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        return self

    def changes(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self.model_fields_set}


def patch_of(model: type[BaseModel], *exclude: str) -> type[Patch]:
    """A version of ``model`` where every field may be left out."""
    fields: dict[str, Any] = {}
    for name, info in model.model_fields.items():
        if name not in exclude:
            kept: Any = info.annotation
            if info.metadata:
                kept = Annotated[(info.annotation, *info.metadata)]
            copied = FieldInfo.from_annotation(kept)
            copied.default = None
            fields[name] = (copied.annotation, copied)
    return create_model(f"{model.__name__}Patch", __base__=Patch, **fields)


def without(model: type[BaseModel], *names: str) -> type[BaseModel]:
    """``model`` minus fields that come from the URL instead of the body."""
    fields: dict[str, Any] = {
        n: (i.annotation, i) for n, i in model.model_fields.items() if n not in names
    }
    return create_model(f"{model.__name__}Body", __base__=Strict, **fields)


class CommandEnvelope(Strict):
    """The one shape every write takes. ``org_id`` and ``actor_id`` come from the session."""

    command: str
    schema_version: Literal[1] = 1
    org_id: UUID
    actor_id: UUID | None
    trigger_src: Trigger
    pending_action_id: UUID | None = None
    idempotency_key: Annotated[str, StringConstraints(min_length=8, max_length=200)]
    occurred_at: AwareDatetime
    payload: dict[str, Any]


class PageParams(Strict):
    limit: int = Field(default=50, ge=1, le=200)
    cursor: str | None = None


