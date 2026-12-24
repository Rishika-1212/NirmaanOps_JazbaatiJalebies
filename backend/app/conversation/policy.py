"""Deterministic rules between "what was heard" and "what may be recorded".

The model only splits a note into clauses and labels them. Every number is read
again from the clause by ``normaliser``; every name must occur in the clause and
match master data exactly once. Anything that fails becomes a question.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Final

from app.conversation.dtos import (
    CLARIFICATION_ORDER,
    MAX_CHOICES,
    BrassBasis,
    Choice,
    Clarification,
    CommandKind,
    CommandPart,
    CommandPayload,
    Confirmation,
    ConfirmationMethod,
    Language,
    MaterialRef,
    PartDraft,
    PendingAction,
    PendingActionStatus,
    Principal,
    Role,
    RuleViolation,
    ScalarValue,
    SessionSnapshot,
    Slot,
    SlotName,
    SlotProvenance,
    UnitCode,
    WorkerCount,
    canonical_decimal,
    compute_payload_hash,
)
from app.conversation.normaliser import (
    MAX_PACK_KG,
    IssueCode,
    Quantity,
    canonical_text,
    find_unit,
    normalise,
    resolve_brass,
)
from app.conversation.ports import MasterDataPort
from app.conversation.templates import PHRASE_BOOK, PhraseKey
from app.conversation.yes_matcher import match_reply
from app.infrastructure.ai.schemas import FieldSeen, TurnCandidate, TurnPart

MAX_FAILED_ANSWERS: Final = 2
MAX_QUESTIONS: Final = 4

_MATERIAL_KINDS = frozenset(
    {CommandKind.RECORD_RECEIPT, CommandKind.RECORD_ISSUE, CommandKind.RECORD_COUNT}
)
_NOT_AMOUNTS = frozenset({UnitCode.PERSON, UnitCode.DAY, UnitCode.HOUR, UnitCode.MM})


# --------------------------------------------------------------------------
# Finance questions
# --------------------------------------------------------------------------

_FINANCE_WORDS = frozenset(
    canonical_text(word)
    for word in (
        "rate rates price bhav bhaav daam kimat keemat wage wages salary pagar majduri majdoori "
        "majuri cash rokad paisa paise payment rupaye rupees cost profit margin balance budget "
        "रेट दर भाव दाम कीमत किंमत मजदूरी मजुरी पगार वेतन तनख्वाह नकद रोकड रोख पैसा पैसे पेमेंट "
        "रुपये रुपए खर्च मुनाफा नफा बजट"
    ).split()
)
_FINANCE_BLOCKED_ROLES = frozenset({Role.SUPERVISOR, Role.STOREKEEPER})
_SPLIT = re.compile(r"[^\w\u0900-\u0963]+")


def mentions_finance(text: str) -> bool:
    return not _FINANCE_WORDS.isdisjoint(_SPLIT.split(canonical_text(text)))


def must_refuse_finance(role: Role, text: str) -> bool:
    """Supervisors and storekeepers get no rate, wage or cash answers.

    A note that also contains a site quantity is still a note, not a question.
    """
    return (
        role in _FINANCE_BLOCKED_ROLES and mentions_finance(text) and not normalise(text).quantities
    )


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------

_TODAY = frozenset(map(canonical_text, ("aaj", "today", "आज")))
_YESTERDAY = frozenset(map(canonical_text, ("yesterday", "काल")))
_TOMORROW = frozenset(map(canonical_text, ("tomorrow", "udya", "उद्या")))
# Hindi "kal" is both yesterday and tomorrow; "parso" is two days either way.
_EITHER_WAY = frozenset(map(canonical_text, ("kal", "कल", "parso", "परसों", "parva", "परवा")))
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_LOCAL_DATE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")


@dataclass(frozen=True, slots=True)
class SpokenDate:
    mentioned: bool
    value: date | None


def spoken_date(text: str, today: date) -> SpokenDate:
    """Resolve a date phrase, or say that one was mentioned but is unclear."""
    plain = canonical_text(text)
    if match := _ISO_DATE.search(plain):
        return SpokenDate(True, _safe_date(*map(int, match.groups())))
    if match := _LOCAL_DATE.search(plain):
        day, month, year = map(int, match.groups())
        return SpokenDate(True, _safe_date(year, month, day))
    words = set(_SPLIT.split(plain))
    options = {
        value
        for vocabulary, value in (
            (_TODAY, today),
            (_YESTERDAY, today - timedelta(days=1)),
            (_TOMORROW, today + timedelta(days=1)),
        )
        if words & vocabulary
    }
    if words & _EITHER_WAY or len(options) > 1:
        return SpokenDate(True, None)
    return SpokenDate(bool(options), options.pop() if options else None)


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


# --------------------------------------------------------------------------
# From a model candidate to drafts
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Scope:
    principal: Principal
    site_id: str
    today: date


@dataclass(frozen=True, slots=True)
class Interpretation:
    drafts: tuple[PartDraft, ...]
    not_included: tuple[str, ...]


def printed_decimal(text: str | None) -> Decimal | None:
    """Parse a plain or comma-grouped number, nothing cleverer."""
    if text is None:
        return None
    plain = canonical_text(text).replace(",", "").strip()
    if not re.fullmatch(r"\d+(\.\d+)?", plain):
        return None
    try:
        return Decimal(plain)
    except InvalidOperation:
        return None


def evidenced(field: FieldSeen, clause: str) -> str | None:
    """The spoken words behind a field, or None if the speaker never said them."""
    seen = canonical_text(field.text_seen or "")
    if not field.legible or not seen or seen not in canonical_text(clause):
        return None
    return seen


def _set(name: SlotName, value: ScalarValue, how: SlotProvenance, label: str | None = None) -> Slot:
    return Slot(name=name, value=value, provenance=how, label=label)


def _missing(name: SlotName) -> Slot:
    return Slot(name=name, provenance=SlotProvenance.MISSING)


class Interpreter:
    def __init__(self, master: MasterDataPort, scope: Scope) -> None:
        self._master = master
        self._scope = scope

    # -- lookups --------------------------------------------------------------

    async def _find(self, name: SlotName, text: str) -> tuple[tuple[str, str], ...]:
        org, site = self._scope.principal.org_id, self._scope.site_id
        if name is SlotName.MATERIAL:
            materials = await self._master.find_materials(org_id=org, site_id=site, text=text)
            return tuple((m.material_id, m.name) for m in materials)
        if name is SlotName.VENDOR:
            vendors = await self._master.find_vendors(org_id=org, site_id=site, text=text)
            return tuple((v.vendor_id, v.name) for v in vendors)
        if name is SlotName.DESTINATION:
            places = await self._master.find_destinations(org_id=org, site_id=site, text=text)
            return tuple((d.destination_id, d.name) for d in places)
        if name is SlotName.TASK:
            tasks = await self._master.find_tasks(
                org_id=org, site_id=site, text=text, on=self._scope.today
            )
            return tuple((t.task_id, t.name) for t in tasks)
        return ()

    async def _resolve(self, name: SlotName, text: str | None) -> Slot:
        """Exactly one match fills the slot. None or several leaves it missing."""
        matches = await self._find(name, text) if text else ()
        if len(matches) != 1:
            return _missing(name)
        return _set(name, matches[0][0], SlotProvenance.SPOKEN, matches[0][1])

    async def material(self, material_id: str) -> MaterialRef | None:
        found = await self._master.find_materials(
            org_id=self._scope.principal.org_id, site_id=self._scope.site_id, text=material_id
        )
        return next((m for m in found if m.material_id == material_id), None)

    # -- whole turn -----------------------------------------------------------

    async def interpret(self, candidate: TurnCandidate) -> Interpretation:
        transcript = canonical_text(candidate.transcript)
        drafts: list[PartDraft] = []
        covered: list[str] = []
        dropped: list[str] = []
        amounts_used: list[str] = []
        for part in candidate.parts:
            clause = canonical_text(part.clause)
            kind = CommandKind(part.kind.value)
            # An invented clause, or one amount recorded twice, is never accepted.
            if not clause or clause not in transcript:
                continue
            if kind in _MATERIAL_KINDS:
                if any(clause in other or other in clause for other in amounts_used):
                    dropped.append(clause)
                    continue
                amounts_used.append(clause)
            draft = await self._draft(kind, clause, part)
            drafts.append(draft)
            covered.append(clause)
        # Anything countable that no accepted clause covers is told to the user.
        for quantity in normalise(transcript).quantities:
            if quantity.unit in {UnitCode.MM, UnitCode.DAY, UnitCode.HOUR}:
                continue
            if not any(quantity.text in clause for clause in covered):
                dropped.append(quantity.text)
        return Interpretation(tuple(drafts), tuple(dict.fromkeys(dropped)))

    async def _draft(self, kind: CommandKind, clause: str, part: TurnPart) -> PartDraft:
        draft = PartDraft(kind=kind, clause=clause).with_slot(self._date_slot(clause, part.date))
        if kind is CommandKind.RECORD_ATTENDANCE:
            return draft.model_copy(update={"workers": workers_in(clause)})
        amounts = [q for q in normalise(clause).quantities if q.unit not in _NOT_AMOUNTS]
        usable = [q for q in amounts if IssueCode.PACK_OR_TOTAL not in q.issues]
        quantity = usable[0] if len(usable) == 1 else None
        draft = self._with_quantity(draft, quantity)
        heard = printed_decimal(part.count.value)
        if heard is not None and draft.value(SlotName.COUNT) not in (None, heard):
            # The model and the number grammar heard different numbers.
            options = (draft.value(SlotName.COUNT), heard)
            draft = draft.with_slot(_missing(SlotName.COUNT)).model_copy(
                update={"count_candidates": options}
            )
        if kind is CommandKind.RECORD_PROGRESS:
            task_text = evidenced(part.task, clause)
            if task_text is None and quantity and quantity.noun:
                task_text = quantity.noun.lower()
            return draft.with_slot(await self._resolve(SlotName.TASK, task_text))
        draft = await self._with_material(draft, clause, part, quantity)
        if kind is CommandKind.RECORD_RECEIPT:
            vendor = await self._resolve(SlotName.VENDOR, evidenced(part.vendor, clause))
            draft = draft.with_slot(vendor)
        if kind is CommandKind.RECORD_ISSUE:
            place = await self._resolve(SlotName.DESTINATION, evidenced(part.destination, clause))
            draft = draft.with_slot(place)
        return draft

    def _date_slot(self, clause: str, field: FieldSeen) -> Slot:
        spoken = spoken_date(clause, self._scope.today)
        if not spoken.mentioned and evidenced(field, clause):
            spoken = SpokenDate(True, None)
        if not spoken.mentioned:
            return _set(SlotName.DATE, self._scope.today, SlotProvenance.CONTEXT)
        if spoken.value is None or spoken.value > self._scope.today:
            return _missing(SlotName.DATE)
        return _set(SlotName.DATE, spoken.value, SlotProvenance.SPOKEN)

    @staticmethod
    def _with_quantity(draft: PartDraft, quantity: Quantity | None) -> PartDraft:
        how = SlotProvenance.SPOKEN
        count, unit, pack = (
            (quantity.value, quantity.unit, quantity.pack_size) if quantity else (None, None, None)
        )
        for name, value in (
            (SlotName.COUNT, count),
            (SlotName.UNIT, unit.value if unit else None),
            (SlotName.PACK_SIZE, pack),
        ):
            draft = draft.with_slot(_missing(name) if value is None else _set(name, value, how))
        return draft.model_copy(
            update={
                "material_hint": quantity.material if quantity else None,
                "brass_basis": quantity.brass_basis if quantity else None,
                "count_candidates": quantity.candidates if quantity else (),
            }
        )

    async def _with_material(
        self, draft: PartDraft, clause: str, part: TurnPart, quantity: Quantity | None
    ) -> PartDraft:
        found = normalise(clause).materials
        hint = quantity.material if quantity and quantity.material else None
        if hint is None and len(found) == 1:
            hint = found[0]
        text = evidenced(part.material, clause) or (
            hint.replace("_", " ").lower() if hint else None
        )
        slot = await self._resolve(SlotName.MATERIAL, text)
        draft = draft.with_slot(slot).model_copy(update={"material_hint": hint})
        pack = draft.value(SlotName.PACK_SIZE)
        said_one_bag = (
            quantity is not None
            and quantity.unit is UnitCode.BAG
            and pack is not None
            and quantity.issues == (IssueCode.COUNT_MISSING,)
        )
        if not said_one_bag:
            return draft
        # "40 kg ki bori aayi": one bag, provided only one material fits the pack.
        if slot.value is None and text is None:
            options = await self._master.materials_with_pack(
                org_id=self._scope.principal.org_id,
                site_id=self._scope.site_id,
                pack_size=canonical_decimal(pack),
                pack_unit=UnitCode.KG.value,
            )
            if len(options) != 1:
                return draft
            draft = draft.with_slot(
                _set(
                    SlotName.MATERIAL,
                    options[0].material_id,
                    SlotProvenance.INFERRED,
                    options[0].name,
                )
            )
        if draft.value(SlotName.MATERIAL) is None:
            return draft
        return draft.with_slot(_set(SlotName.COUNT, Decimal(1), SlotProvenance.INFERRED))

    # -- answers to a question --------------------------------------------------

    async def answer(
        self, draft: PartDraft, slot: SlotName, text: str, how: SlotProvenance
    ) -> PartDraft | None:
        """Apply one answer, or return None if it does not answer the question."""
        if slot is SlotName.COUNT:
            return self._answer_count(draft, text, how)
        if slot is SlotName.PACK_SIZE:
            size = _single_number(text, UnitCode.KG)
            if size is None or not 0 < size <= MAX_PACK_KG:
                return None
            return draft.with_slot(_set(slot, size, how))
        if slot is SlotName.UNIT:
            return _answer_unit(draft, text, how)
        if slot is SlotName.DATE:
            spoken = spoken_date(text, self._scope.today)
            if spoken.value is None or spoken.value > self._scope.today:
                return None
            return draft.with_slot(_set(slot, spoken.value, how))
        matches = await self._find(slot, text)
        exact = [m for m in matches if m[0] == text] or list(matches)
        if len(exact) != 1:
            return None
        updated = draft.with_slot(_set(slot, exact[0][0], how, exact[0][1]))
        if slot is SlotName.MATERIAL:
            updated = updated.model_copy(update={"material_hint": None})
        return updated

    @staticmethod
    def _answer_count(draft: PartDraft, text: str, how: SlotProvenance) -> PartDraft | None:
        if draft.kind is CommandKind.RECORD_ATTENDANCE:
            workers = workers_in(text)
            if workers:
                return draft.model_copy(update={"workers": workers})
            number = _single_number(text, None)
            if number is None or len(draft.workers) > 1:
                return None
            trade = draft.workers[0].trade if draft.workers else "LABOUR"
            return draft.model_copy(update={"workers": (WorkerCount(trade=trade, count=number),)})
        found = [q for q in normalise(text).quantities if q.unit not in _NOT_AMOUNTS]
        if len(found) == 1 and found[0].value is not None:
            answer = draft.with_slot(_set(SlotName.COUNT, found[0].value, how))
            if found[0].unit and draft.value(SlotName.UNIT) is None:
                answer = answer.with_slot(_set(SlotName.UNIT, found[0].unit.value, how))
            elif found[0].unit and found[0].unit.value != draft.value(SlotName.UNIT):
                return None
            if found[0].pack_size is not None:
                answer = answer.with_slot(_set(SlotName.PACK_SIZE, found[0].pack_size, how))
            return answer.model_copy(update={"count_candidates": ()})
        number = _single_number(text, None)
        if number is None:
            return None
        return draft.with_slot(_set(SlotName.COUNT, number, how)).model_copy(
            update={"count_candidates": ()}
        )

    # -- corrections ------------------------------------------------------------

    async def correct(
        self, drafts: tuple[PartDraft, ...], text: str
    ) -> tuple[PartDraft, ...] | None:
        """Apply a spoken correction to exactly one part, or return None to re-ask."""
        found = normalise(text)
        if len(found.quantities) + len(found.bare_numbers) > 1:
            return None
        if found.quantities:
            return await self._correct_quantity(drafts, found.quantities[0], text)
        if len(drafts) != 1:
            return None
        draft = drafts[0]
        if found.bare_numbers:
            count = found.bare_numbers[0]
            if draft.kind is not CommandKind.RECORD_ATTENDANCE:
                return (draft.with_slot(_set(SlotName.COUNT, count, SlotProvenance.SPOKEN)),)
            if len(draft.workers) != 1:
                return None
            worker = WorkerCount(trade=draft.workers[0].trade, count=count)
            return (draft.model_copy(update={"workers": (worker,)}),)
        if found.issues:
            return None
        if len(found.materials) == 1 and draft.kind in _MATERIAL_KINDS:
            slot = await self._resolve(
                SlotName.MATERIAL, found.materials[0].replace("_", " ").lower()
            )
            hint = {"material_hint": found.materials[0]}
            return (draft.with_slot(slot).model_copy(update=hint),)
        spoken = spoken_date(text, self._scope.today)
        if spoken.mentioned:
            valid = spoken.value is not None and spoken.value <= self._scope.today
            slot = (
                _set(SlotName.DATE, spoken.value, SlotProvenance.SPOKEN)
                if valid and spoken.value
                else _missing(SlotName.DATE)
            )
            return (draft.with_slot(slot),)
        return await self._correct_name(draft, text)

    async def _correct_name(self, draft: PartDraft, text: str) -> tuple[PartDraft, ...] | None:
        """ "vendor Sharma hai": accept only if one name of one kind matches."""
        names = {
            CommandKind.RECORD_RECEIPT: (SlotName.MATERIAL, SlotName.VENDOR),
            CommandKind.RECORD_ISSUE: (SlotName.MATERIAL, SlotName.DESTINATION),
            CommandKind.RECORD_COUNT: (SlotName.MATERIAL,),
            CommandKind.RECORD_PROGRESS: (SlotName.TASK,),
        }.get(draft.kind, ())
        hits = [slot for name in names if (slot := await self._resolve(name, text)).value]
        return (draft.with_slot(hits[0]),) if len(hits) == 1 else None

    async def _correct_quantity(
        self, drafts: tuple[PartDraft, ...], quantity: Quantity, text: str
    ) -> tuple[PartDraft, ...] | None:
        if quantity.unit is UnitCode.PERSON:
            return _correct_workers(drafts, quantity)
        targets = [i for i, d in enumerate(drafts) if d.kind is not CommandKind.RECORD_ATTENDANCE]
        if len(targets) > 1 and quantity.material:
            targets = [i for i in targets if drafts[i].material_hint == quantity.material]
        if len(targets) > 1 and quantity.unit:
            targets = [i for i in targets if drafts[i].value(SlotName.UNIT) == quantity.unit.value]
        if len(targets) != 1:
            return None
        index = targets[0]
        old = drafts[index]
        is_bag = old.value(SlotName.UNIT) == UnitCode.BAG.value
        if is_bag and quantity.unit is UnitCode.KG:
            # "50 kilo wali" changes the bag; a plain "50 kilo" is unclear.
            if quantity.value is None or not _DESCRIBES_BAG.search(canonical_text(text)):
                return None
            if not 0 < quantity.value <= MAX_PACK_KG:
                return None
            new = old.with_slot(_set(SlotName.PACK_SIZE, quantity.value, SlotProvenance.SPOKEN))
            return _replace(drafts, index, new)
        new = old
        if quantity.value is None and IssueCode.COUNT_MISSING not in quantity.issues:
            new = new.with_slot(_missing(SlotName.COUNT))
            new = new.model_copy(update={"count_candidates": quantity.candidates})
        elif quantity.value is not None:
            new = new.with_slot(_set(SlotName.COUNT, quantity.value, SlotProvenance.SPOKEN))
            new = new.model_copy(update={"count_candidates": ()})
        if quantity.unit and quantity.unit.value != old.value(SlotName.UNIT):
            new = new.with_slot(_set(SlotName.UNIT, quantity.unit.value, SlotProvenance.SPOKEN))
            new = new.with_slot(_missing(SlotName.PACK_SIZE))
            basis = quantity.brass_basis or resolve_brass(material=old.material_hint)
            new = new.model_copy(update={"brass_basis": basis})
        if quantity.pack_size is not None:
            new = new.with_slot(_set(SlotName.PACK_SIZE, quantity.pack_size, SlotProvenance.SPOKEN))
        if quantity.material and quantity.material != old.material_hint:
            if old.kind not in _MATERIAL_KINDS:
                return None
            slot = await self._resolve(
                SlotName.MATERIAL, quantity.material.replace("_", " ").lower()
            )
            new = new.with_slot(slot).model_copy(update={"material_hint": quantity.material})
        return _replace(drafts, index, new)

    # -- choices ------------------------------------------------------------------

    async def choices(self, draft: PartDraft, slot: SlotName) -> tuple[Choice, ...]:
        """At most three tappable answers; empty when any list would be a guess."""
        if slot is SlotName.COUNT:
            options = tuple(dict.fromkeys(draft.count_candidates))
            if len(options) > MAX_CHOICES:
                return ()
            return tuple(
                Choice(value=canonical_decimal(n), label=canonical_decimal(n)) for n in options
            )
        if slot is SlotName.PACK_SIZE:
            material_id = draft.value(SlotName.MATERIAL)
            material = await self.material(material_id) if material_id else None
            packs = [p.size for p in material.packs if p.unit is UnitCode.KG] if material else []
            return tuple(
                Choice(value=canonical_decimal(p), label=f"{canonical_decimal(p)} kg")
                for p in packs[:MAX_CHOICES]
            )
        if slot is SlotName.DATE:
            days = (self._scope.today, self._scope.today - timedelta(days=1))
            return tuple(Choice(value=d.isoformat(), label=f"{d:%d-%m-%Y}") for d in days)
        if slot is SlotName.UNIT:
            if draft.value(SlotName.UNIT) == UnitCode.BRASS.value:
                return tuple(Choice(value=b.value, label=b.value) for b in BrassBasis)
            return tuple(
                Choice(value=u.value, label=u.value)
                for u in (UnitCode.BAG, UnitCode.KG, UnitCode.NOS)
            )
        if slot is SlotName.MATERIAL and draft.material_hint is None:
            pack = draft.value(SlotName.PACK_SIZE)
            if pack is None:
                return ()
            packed = await self._master.materials_with_pack(
                org_id=self._scope.principal.org_id,
                site_id=self._scope.site_id,
                pack_size=canonical_decimal(pack),
                pack_unit=UnitCode.KG.value,
            )
            return tuple(Choice(value=m.material_id, label=m.name) for m in packed[:MAX_CHOICES])
        text = draft.material_hint if slot is SlotName.MATERIAL else None
        matches = await self._find(slot, text.replace("_", " ").lower()) if text else ()
        return tuple(Choice(value=i, label=name) for i, name in matches[:MAX_CHOICES])


_DESCRIBES_BAG = re.compile(r"\b(wali|wala|wale|vali|each|per)\b|वाली|वाला|ची\b")


def workers_in(text: str) -> tuple[WorkerCount, ...]:
    totals: dict[str, Decimal | None] = {}
    for quantity in normalise(text).quantities:
        if quantity.unit is UnitCode.PERSON and quantity.noun:
            if quantity.noun in totals:
                totals[quantity.noun] = None  # said twice: ask, do not add up
            else:
                totals[quantity.noun] = quantity.value
    return tuple(WorkerCount(trade=trade, count=count) for trade, count in totals.items())


def _correct_workers(
    drafts: tuple[PartDraft, ...], quantity: Quantity
) -> tuple[PartDraft, ...] | None:
    targets = [i for i, d in enumerate(drafts) if d.kind is CommandKind.RECORD_ATTENDANCE]
    if len(targets) != 1 or quantity.noun is None:
        return None
    draft = drafts[targets[0]]
    if quantity.noun not in {w.trade for w in draft.workers}:
        return None
    workers = tuple(
        WorkerCount(trade=w.trade, count=quantity.value) if w.trade == quantity.noun else w
        for w in draft.workers
    )
    return _replace(drafts, targets[0], draft.model_copy(update={"workers": workers}))


def _replace(drafts: tuple[PartDraft, ...], index: int, new: PartDraft) -> tuple[PartDraft, ...]:
    return tuple(new if i == index else d for i, d in enumerate(drafts))


def _single_number(text: str, unit: UnitCode | None) -> Decimal | None:
    """One clean number, optionally carrying ``unit``; otherwise None."""
    found = normalise(text)
    if found.issues:
        return None
    if not found.quantities and len(found.bare_numbers) == 1:
        return found.bare_numbers[0]
    if unit and not found.bare_numbers and len(found.quantities) == 1:
        quantity = found.quantities[0]
        return quantity.value if quantity.unit is unit else None
    return None


def _answer_unit(draft: PartDraft, text: str, how: SlotProvenance) -> PartDraft | None:
    if draft.value(SlotName.UNIT) == UnitCode.BRASS.value:
        plain = canonical_text(text).upper()
        named = find_unit(text)
        basis = (
            BrassBasis(plain)
            if plain in set(BrassBasis)
            else BrassBasis(named.value)
            if named in {UnitCode.CFT, UnitCode.SQFT}
            else None
        )
        return draft.model_copy(update={"brass_basis": basis}) if basis else None
    plain = canonical_text(text).upper()
    unit = UnitCode(plain) if plain in set(UnitCode) else find_unit(text)
    if unit is None or unit in _NOT_AMOUNTS:
        return None
    basis = resolve_brass(material=draft.material_hint) if unit is UnitCode.BRASS else None
    updated = draft.with_slot(_set(SlotName.UNIT, unit.value, how))
    return updated.model_copy(update={"brass_basis": basis})


# --------------------------------------------------------------------------
# Which question comes next
# --------------------------------------------------------------------------

_REQUIRED: Final[Mapping[CommandKind, frozenset[SlotName]]] = {
    CommandKind.RECORD_RECEIPT: frozenset(
        {SlotName.MATERIAL, SlotName.COUNT, SlotName.UNIT, SlotName.VENDOR}
    ),
    CommandKind.RECORD_ISSUE: frozenset(
        {SlotName.MATERIAL, SlotName.COUNT, SlotName.UNIT, SlotName.DESTINATION}
    ),
    CommandKind.RECORD_COUNT: frozenset({SlotName.MATERIAL, SlotName.COUNT, SlotName.UNIT}),
    CommandKind.RECORD_PROGRESS: frozenset({SlotName.COUNT, SlotName.UNIT, SlotName.TASK}),
    CommandKind.RECORD_ATTENDANCE: frozenset(),
}


def missing_slots(draft: PartDraft) -> tuple[SlotName, ...]:
    """Everything still needed, already in the order it must be asked."""
    needed = {name for name in _REQUIRED[draft.kind] if draft.value(name) is None}
    unit = draft.value(SlotName.UNIT)
    if unit == UnitCode.BAG.value and draft.value(SlotName.PACK_SIZE) is None:
        needed.add(SlotName.PACK_SIZE)
    if unit == UnitCode.BRASS.value and draft.brass_basis is None:
        needed.add(SlotName.UNIT)
    if draft.kind is CommandKind.RECORD_ATTENDANCE and (
        not draft.workers or any(w.count is None for w in draft.workers)
    ):
        needed.add(SlotName.COUNT)
    if draft.value(SlotName.DATE) is None:
        needed.add(SlotName.DATE)
    return tuple(name for name in CLARIFICATION_ORDER if name in needed)


def next_gap(drafts: Sequence[PartDraft]) -> tuple[int, SlotName] | None:
    for index, draft in enumerate(drafts):
        if missing := missing_slots(draft):
            return index, missing[0]
    return None


def clarification_phrase(draft: PartDraft, slot: SlotName) -> PhraseKey:
    if slot is SlotName.UNIT:
        is_brass = draft.value(SlotName.UNIT) == UnitCode.BRASS.value
        return PhraseKey.CLARIFY_BRASS if is_brass else PhraseKey.CLARIFY_UNIT
    if slot is SlotName.COUNT and draft.count_candidates:
        return PhraseKey.CLARIFY_NUMBER
    return PhraseKey(f"clarify.{slot.value}")


async def build_question(
    interpreter: Interpreter, drafts: Sequence[PartDraft], *, failed_attempts: int
) -> Clarification | None:
    gap = next_gap(drafts)
    if gap is None:
        return None
    index, slot = gap
    keypad = failed_attempts >= MAX_FAILED_ANSWERS
    return Clarification(
        part_index=index,
        slot=slot,
        phrase_key=clarification_phrase(drafts[index], slot).value,
        choices=await interpreter.choices(drafts[index], slot),
        use_keypad=keypad,
    )


# --------------------------------------------------------------------------
# Payload and read-back
# --------------------------------------------------------------------------


def build_payload(drafts: Sequence[PartDraft], site_id: str) -> CommandPayload:
    """Freeze complete drafts. Several facts become one RECORD_BUNDLE, one hash."""
    if not drafts or next_gap(drafts) is not None:
        raise ValueError("every part must be complete before a payload is built")
    parts = tuple(_command_part(draft) for draft in drafts)
    kind = parts[0].kind if len(parts) == 1 else CommandKind.RECORD_BUNDLE
    return CommandPayload(kind=kind, site_id=site_id, parts=parts)


def _command_part(draft: PartDraft) -> CommandPart:
    fields: dict[str, ScalarValue | None] = {"date": draft.value(SlotName.DATE)}
    if draft.kind is CommandKind.RECORD_ATTENDANCE:
        fields |= {f"workers.{w.trade}": w.count for w in draft.workers}
        return CommandPart(kind=draft.kind, fields=fields)
    fields["count"] = draft.value(SlotName.COUNT)
    fields["unit"] = draft.value(SlotName.UNIT)
    if draft.value(SlotName.UNIT) == UnitCode.BAG.value:
        fields["pack_size"] = draft.value(SlotName.PACK_SIZE)
        fields["pack_unit"] = UnitCode.KG.value
    if draft.brass_basis and draft.value(SlotName.UNIT) == UnitCode.BRASS.value:
        fields["brass_basis"] = draft.brass_basis.value
    for name in (SlotName.MATERIAL, SlotName.VENDOR, SlotName.DESTINATION, SlotName.TASK):
        if name in _REQUIRED[draft.kind]:
            fields[f"{name.value}_id"] = draft.value(name)
    return CommandPart(kind=draft.kind, fields=fields)


def readback_lines(drafts: Sequence[PartDraft], language: Language, today: date) -> tuple[str, ...]:
    return tuple(_line(draft, language, today) for draft in drafts)


def _line(draft: PartDraft, language: Language, today: date) -> str:
    book = PHRASE_BOOK

    def label(name: SlotName) -> str:
        slot = draft.slot(name)
        return (slot.label or str(slot.value)) if slot else ""

    if draft.kind is CommandKind.RECORD_ATTENDANCE:
        summary = ", ".join(
            f"{w.trade.lower()} {canonical_decimal(w.count)}"
            for w in draft.workers
            if w.count is not None
        )
        line = book.render(PhraseKey.LINE_ATTENDANCE, language, summary=summary).text
    else:
        pack = draft.value(SlotName.PACK_SIZE)
        unit = UnitCode(draft.value(SlotName.UNIT))
        has_pack = unit is UnitCode.BAG and pack is not None
        amount = book.render_amount(
            language,
            value=draft.value(SlotName.COUNT),
            unit=unit,
            pack_size=pack if has_pack else None,
            pack_unit=UnitCode.KG if has_pack else None,
        )
        if draft.kind is CommandKind.RECORD_PROGRESS:
            line = book.render(
                PhraseKey.LINE_PROGRESS, language, task=label(SlotName.TASK), amount=amount
            ).text
        elif draft.kind is CommandKind.RECORD_ISSUE:
            line = book.render(
                PhraseKey.LINE_ISSUE,
                language,
                material=label(SlotName.MATERIAL),
                amount=amount,
                destination=label(SlotName.DESTINATION),
            ).text
        elif draft.kind is CommandKind.RECORD_COUNT:
            line = book.render(
                PhraseKey.LINE_COUNT, language, material=label(SlotName.MATERIAL), amount=amount
            ).text
        else:
            line = book.render(
                PhraseKey.LINE_RECEIPT,
                language,
                material=label(SlotName.MATERIAL),
                amount=amount,
                vendor=label(SlotName.VENDOR),
            ).text
    when = draft.value(SlotName.DATE)
    if when != today:
        line = book.render(PhraseKey.LINE_DATED, language, line=line, date=f"{when:%d-%m-%Y}").text
    return line


# --------------------------------------------------------------------------
# The eight confirmation checks
# --------------------------------------------------------------------------


class ConfirmationFailure(StrEnum):
    WRONG_OWNER = "WRONG_OWNER"
    NOT_ACTIVE = "NOT_ACTIVE"
    STALE_VERSION = "STALE_VERSION"
    READBACK_INCOMPLETE = "READBACK_INCOMPLETE"
    EXPIRED = "EXPIRED"
    NOT_AN_EXACT_YES = "NOT_AN_EXACT_YES"
    PERMISSION_REVOKED = "PERMISSION_REVOKED"
    RULES_FAILED = "RULES_FAILED"


def check_confirmation(
    *,
    principal: Principal,
    session: SessionSnapshot,
    action: PendingAction,
    confirmation: Confirmation,
    answer_began_at: datetime,
    permitted: bool,
    violations: Iterable[RuleViolation],
) -> tuple[ConfirmationFailure, ...]:
    """Run all eight checks and return every failure, in check order.

    ``confirmation.confirmed_at`` must be the server's receipt time.
    ``answer_began_at`` is when the speaker started answering, so a "haan" said
    over the top of the read-back does not count.
    """
    owner = (principal.org_id, principal.user_id)
    failures: list[ConfirmationFailure] = []
    if (
        (session.org_id, session.user_id) != owner
        or (action.org_id, action.user_id) != owner
        or action.session_id != session.session_id
    ):
        failures.append(ConfirmationFailure.WRONG_OWNER)
    if (
        action.status is not PendingActionStatus.ACTIVE
        or session.active_action_id != action.action_id
    ):
        failures.append(ConfirmationFailure.NOT_ACTIVE)
    if (
        confirmation.action_id != action.action_id
        or confirmation.version != action.version
        or confirmation.payload_hash != action.payload_hash
        or compute_payload_hash(action.payload) != action.payload_hash
    ):
        failures.append(ConfirmationFailure.STALE_VERSION)
    if action.readback_done_at is None or answer_began_at < action.readback_done_at:
        failures.append(ConfirmationFailure.READBACK_INCOMPLETE)
    if confirmation.confirmed_at >= action.expires_at:
        failures.append(ConfirmationFailure.EXPIRED)
    if (
        confirmation.method is ConfirmationMethod.VOICE
        and not match_reply(confirmation.utterance or "").confirms
    ):
        failures.append(ConfirmationFailure.NOT_AN_EXACT_YES)
    if not permitted:
        failures.append(ConfirmationFailure.PERMISSION_REVOKED)
    if tuple(violations):
        failures.append(ConfirmationFailure.RULES_FAILED)
    return tuple(failures)
