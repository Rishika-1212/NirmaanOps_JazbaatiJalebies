"""Organizer twist (free text or voice) to a validated array of primitives.

The model proposes. This module then checks every clause against the source text,
re-reads every number, resolves every name against master data and every date
against the calendar. One problem refuses the whole batch: applying half of a
rule change is worse than asking again. Nothing is applied here.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from app.conversation.dtos import (
    FrozenFields,
    Language,
    ScalarValue,
    StrictModel,
    UnitCode,
)
from app.conversation.normaliser import IssueCode, canonical_text, normalise
from app.conversation.policy import spoken_date
from app.conversation.ports import MasterDataPort
from app.infrastructure.ai.ports import (
    ExtractionKind,
    ExtractionPort,
    ExtractionRequest,
    Media,
)
from app.infrastructure.ai.schemas import (
    AllowSubstitute,
    BlockAction,
    EntityMention,
    EntityType,
    FieldSeen,
    MarkUnavailable,
    NotifyRole,
    RequireApproval,
    RequireProof,
    SetLimit,
    TwistPrimitive,
    TwistPrimitiveBatch,
)


class RefusalCode(StrEnum):
    NOTHING_FOUND = "NOTHING_FOUND"
    UNSUPPORTED_REQUEST = "UNSUPPORTED_REQUEST"
    NOT_IN_SOURCE = "NOT_IN_SOURCE"
    UNKNOWN_ENTITY = "UNKNOWN_ENTITY"
    AMBIGUOUS_ENTITY = "AMBIGUOUS_ENTITY"
    SUBJECT_REQUIRED = "SUBJECT_REQUIRED"
    UNCLEAR_AMOUNT = "UNCLEAR_AMOUNT"
    UNCLEAR_DATE = "UNCLEAR_DATE"
    INVALID_DATE_RANGE = "INVALID_DATE_RANGE"
    SAME_SUBSTITUTE = "SAME_SUBSTITUTE"


class Refusal(StrictModel):
    code: RefusalCode
    clause: str
    options: tuple[str, ...] = ()


class ResolvedPrimitive(StrictModel):
    primitive: str
    clause: str
    params: FrozenFields


class TwistResult(StrictModel):
    """Either every primitive resolved, or none are returned."""

    source_text: str
    primitives: tuple[ResolvedPrimitive, ...] = ()
    refusals: tuple[Refusal, ...] = ()
    model_id: str
    prompt_version: str
    schema_version: str
    requires_confirmation: Literal[True] = True

    @property
    def accepted(self) -> bool:
        return bool(self.primitives) and not self.refusals

    def to_json_array(self) -> str:
        rows = [item.model_dump(mode="json") for item in self.primitives]
        return json.dumps(rows, ensure_ascii=False)


class _RefuseError(Exception):
    def __init__(self, code: RefusalCode, options: tuple[str, ...] = ()) -> None:
        super().__init__(code)
        self.code = code
        self.options = options


class TwistParser:
    def __init__(self, extractor: ExtractionPort, master: MasterDataPort) -> None:
        self._extractor = extractor
        self._master = master

    async def parse(
        self,
        *,
        org_id: str,
        site_id: str,
        language: Language,
        today: date,
        text: str | None = None,
        voice: Media | None = None,
    ) -> TwistResult:
        """Raise ``AIError`` if extraction fails; otherwise accept or refuse."""
        result = await self._extractor.extract(
            ExtractionRequest(kind=ExtractionKind.TWIST, language=language, text=text, media=voice)
        )
        batch = result.candidate
        assert isinstance(batch, TwistPrimitiveBatch)
        # For typed input the original is the source, whatever the model echoed.
        source = text if text is not None else batch.source_text
        resolver = _Resolver(self._master, org_id, site_id, today, canonical_text(source))
        resolved: list[ResolvedPrimitive] = []
        refusals = [
            Refusal(code=RefusalCode.UNSUPPORTED_REQUEST, clause=clause)
            for clause in batch.unmapped
        ]
        for item in batch.primitives:
            try:
                resolved.append(await resolver.resolve(item))
            except _RefuseError as error:
                refusals.append(Refusal(code=error.code, clause=item.clause, options=error.options))
        if not batch.primitives and not refusals:
            refusals.append(Refusal(code=RefusalCode.NOTHING_FOUND, clause=source[:1000]))
        return TwistResult(
            source_text=source,
            primitives=() if refusals else tuple(resolved),
            refusals=tuple(refusals),
            model_id=result.model_id,
            prompt_version=result.prompt_version,
            schema_version=result.schema_version,
        )


class _Resolver:
    def __init__(
        self, master: MasterDataPort, org_id: str, site_id: str, today: date, source: str
    ) -> None:
        self._master = master
        self._org = org_id
        self._site = site_id
        self._today = today
        self._source = source

    async def resolve(self, item: TwistPrimitive) -> ResolvedPrimitive:
        clause = canonical_text(item.clause)
        if not clause or clause not in self._source:
            raise _RefuseError(RefusalCode.NOT_IN_SOURCE)
        needs_subject = isinstance(item, MarkUnavailable | AllowSubstitute | SetLimit)
        params: dict[str, ScalarValue | None] = {}
        params |= await self._entity("subject", item.subject, clause, required=needs_subject)
        starts, ends = self._date(item.starts_on, clause), self._date(item.ends_on, clause)
        if starts and ends and ends < starts:
            raise _RefuseError(RefusalCode.INVALID_DATE_RANGE)
        params |= {"starts_on": starts, "ends_on": ends}
        match item:
            case SetLimit():
                amount = self._amount(item.amount, clause, required=True)
                params |= {"metric": item.metric.value, **amount}
            case RequireApproval():
                params |= {"action": item.action.value, "approver": item.approver.value}
                params |= self._amount(item.above, clause, required=False)
            case RequireProof():
                params |= {"action": item.action.value, "proof": item.proof.value}
            case BlockAction():
                params["action"] = item.action.value
            case NotifyRole():
                params |= {"action": item.action.value, "role": item.role.value}
            case AllowSubstitute():
                params |= await self._entity("substitute", item.substitute, clause, required=True)
                if (
                    params["subject_type"] != EntityType.MATERIAL.value
                    or params["substitute_type"] != EntityType.MATERIAL.value
                ):
                    raise _RefuseError(RefusalCode.SUBJECT_REQUIRED)
                if params["subject_id"] == params["substitute_id"]:
                    raise _RefuseError(RefusalCode.SAME_SUBSTITUTE)
            case MarkUnavailable():
                pass
        return ResolvedPrimitive(primitive=item.primitive, clause=item.clause, params=params)

    async def _entity(
        self, role: str, mention: EntityMention, clause: str, *, required: bool
    ) -> Mapping[str, str | None]:
        if mention.type is EntityType.UNSCOPED:
            if required or mention.text_seen:
                raise _RefuseError(RefusalCode.SUBJECT_REQUIRED)
            return {f"{role}_type": mention.type.value, f"{role}_id": None}
        seen = canonical_text(mention.text_seen or "")
        if not seen or seen not in clause:
            raise _RefuseError(RefusalCode.NOT_IN_SOURCE)
        found = await self._lookup(mention.type, seen)
        if not found:
            raise _RefuseError(RefusalCode.UNKNOWN_ENTITY)
        if len(found) > 1:
            names = tuple(name for _, name in found)
            raise _RefuseError(RefusalCode.AMBIGUOUS_ENTITY, names)
        return {
            f"{role}_type": mention.type.value,
            f"{role}_id": found[0][0],
            f"{role}_name": found[0][1],
        }

    async def _lookup(self, kind: EntityType, text: str) -> tuple[tuple[str, str], ...]:
        if kind is EntityType.SITE:
            sites = await self._master.find_sites(org_id=self._org, text=text)
            return tuple((s.site_id, s.name) for s in sites)
        scope: dict[str, Any] = {"org_id": self._org, "site_id": self._site, "text": text}
        if kind is EntityType.MATERIAL:
            return tuple(
                (m.material_id, m.name) for m in await self._master.find_materials(**scope)
            )
        if kind is EntityType.VENDOR:
            return tuple((v.vendor_id, v.name) for v in await self._master.find_vendors(**scope))
        if kind is EntityType.TASK:
            return tuple((t.task_id, t.name) for t in await self._master.find_tasks(**scope))
        return tuple(
            (d.destination_id, d.name) for d in await self._master.find_destinations(**scope)
        )

    def _date(self, field: FieldSeen, clause: str) -> date | None:
        seen = canonical_text(field.text_seen or "")
        if not seen:
            if field.value:
                raise _RefuseError(RefusalCode.UNCLEAR_DATE)  # a date nobody wrote
            return None
        if seen not in clause:
            raise _RefuseError(RefusalCode.NOT_IN_SOURCE)
        found = spoken_date(seen, self._today).value
        if found is None:
            raise _RefuseError(RefusalCode.UNCLEAR_DATE)
        return found

    @staticmethod
    def _amount(
        field: FieldSeen, clause: str, *, required: bool
    ) -> Mapping[str, Decimal | str | None]:
        seen = canonical_text(field.text_seen or "")
        if not seen:
            if required or field.value:
                raise _RefuseError(RefusalCode.UNCLEAR_AMOUNT)
            return {"amount": None, "unit": None}
        if seen not in clause:
            raise _RefuseError(RefusalCode.NOT_IN_SOURCE)
        found = normalise(seen).quantities
        # A limit in bags is meaningful without a pack size; everything else is not.
        tolerated = {IssueCode.PACK_SIZE_REQUIRED}
        if (
            len(found) != 1
            or found[0].value is None
            or (unit := found[0].unit) is None
            or not set(found[0].issues) <= tolerated
        ):
            raise _RefuseError(RefusalCode.UNCLEAR_AMOUNT)
        value = found[0].value
        pack = found[0].pack_size if unit is UnitCode.BAG else None
        return {"amount": value, "unit": unit.value, "pack_size_kg": pack}
