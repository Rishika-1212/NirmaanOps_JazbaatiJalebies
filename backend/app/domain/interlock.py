"""Can this task be staffed and supplied? Four checks in a fixed order, each explained."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.domain.common import ZERO, plain

EARTH_KM = 6371.0088
SHIFTS = ("AM", "PM", "FULL")


@dataclass(frozen=True, slots=True)
class Place:
    lat: Decimal | None = None
    lng: Decimal | None = None
    zone: str | None = None


@dataclass(frozen=True, slots=True)
class Candidate:
    id: object
    name: str
    skills: frozenset[str]
    place: Place
    booked_shifts: frozenset[str] = frozenset()  # shifts already taken on the requested date


@dataclass(frozen=True, slots=True)
class MaterialNeed:
    material_id: object
    name: str
    required: Decimal
    book: Decimal
    verified: Decimal
    in_transit_po_qty: Decimal = ZERO
    in_transit_po_eta: date | None = None


@dataclass(frozen=True, slots=True)
class EquipmentNeed:
    type: str
    available: int
    booked_by_others: int
    required: int = 1


@dataclass(frozen=True, slots=True)
class Request:
    on: date
    shift: str
    gang: Mapping[str, int]
    place: Place
    max_km: Decimal = Decimal(25)
    road_factor: Decimal = Decimal("1.4")
    materials: Sequence[MaterialNeed] = ()
    equipment: Sequence[EquipmentNeed] = ()


@dataclass(frozen=True, slots=True)
class Decision:
    feasible: bool
    selected: tuple[object, ...]
    blockers: tuple[dict[str, Any], ...]
    assignment_explanation: dict[str, Any] = field(default_factory=dict)


def shifts_clash(a: str, b: str) -> bool:
    return a == b or "FULL" in (a, b)


def road_km(a: Place, b: Place, road_factor: Decimal) -> Decimal | None:
    """Straight-line distance times a road factor, or ``None`` if a location is missing."""
    if a.lat is None or a.lng is None or b.lat is None or b.lng is None:
        return None
    la1, lo1, la2, lo2 = (math.radians(float(v)) for v in (a.lat, a.lng, b.lat, b.lng))
    h = (
        math.sin((la2 - la1) / 2) ** 2
        + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    )
    straight = 2 * EARTH_KM * math.asin(math.sqrt(h))
    return Decimal(f"{straight:.3f}") * road_factor


def decide(request: Request, candidates: Sequence[Candidate]) -> Decision:
    funnel: list[dict[str, Any]] = []
    pool = list(candidates)

    def stage(name: str, reason_for: Any) -> None:
        nonlocal pool
        kept, dropped = [], []
        for person in pool:
            reason = reason_for(person)
            if reason:
                dropped.append({"worker_id": person.id, "name": person.name, "reason": reason})
            else:
                kept.append(person)
        funnel.append({
            "stage": name, "before": len(pool), "after": len(kept), "eliminated": dropped
        })
        pool = kept

    needed = {skill for skill, count in request.gang.items() if count > 0}
    distance: dict[object, Decimal] = {}

    def too_far(person: Candidate) -> str | None:
        km = road_km(person.place, request.place, request.road_factor)
        if km is not None:
            distance[person.id] = km
            return f"{km:.1f} km away, limit {request.max_km} km" if km > request.max_km else None
        if request.place.zone and person.place.zone == request.place.zone:
            return None
        return "location unknown and not in the same zone"

    stage("skill", lambda p: None if p.skills & needed else "does not have a needed skill")
    stage("availability", lambda p: next(
        (f"already booked for {s}" for s in sorted(p.booked_shifts)
         if shifts_clash(s, request.shift)), None,
    ))
    stage("travel", too_far)

    blockers: list[dict[str, Any]] = []
    # People with fewer matching skills are placed first, so a mason-carpenter is kept for
    # whichever trade is short. Augmenting paths make the result independent of that order.
    slots = [skill for skill, count in sorted(request.gang.items()) for _ in range(count)]
    order = sorted(pool, key=lambda p: (
        len(p.skills & needed), distance.get(p.id, ZERO), p.name, str(p.id)
    ))
    holder: dict[int, Candidate] = {}

    def place(slot: int, seen: set[object]) -> bool:
        for person in order:
            if slots[slot] in person.skills and person.id not in seen:
                seen.add(person.id)
                current = next((s for s, p in holder.items() if p.id == person.id), None)
                if current is None or place(current, seen):
                    holder[slot] = person
                    return True
        return False

    missing: dict[str, int] = {}
    for index, skill in enumerate(slots):
        if not place(index, set()):
            missing[skill] = missing.get(skill, 0) + 1
    selected = [holder[i].id for i in sorted(holder)]
    for skill, count in missing.items():
        blockers.append({"check": "people", "skill": skill, "short_by": count})

    supply: list[dict[str, Any]] = []
    for need in request.materials:
        usable = min(need.book, need.verified)
        short = max(need.required - usable, ZERO)
        entry = {
            "material_id": need.material_id, "name": need.name, "required": need.required,
            "book": need.book, "verified": need.verified, "usable": usable, "short_by": short,
            "in_transit_po_eta": need.in_transit_po_eta,
        }
        # A delivery counts only if it is due by the day of work and covers the gap.
        covered = (
            short > 0 and need.in_transit_po_eta is not None
            and need.in_transit_po_eta <= request.on and need.in_transit_po_qty >= short
        )
        entry["covered_by_delivery"] = covered
        supply.append(entry)
        if short > 0 and not covered:
            blockers.append({"check": "material", **entry})
    for tool in request.equipment:
        free = tool.available - tool.booked_by_others
        supply.append({"equipment": tool.type, "available": tool.available,
                       "booked_by_others": tool.booked_by_others, "free": max(free, 0)})
        if free < tool.required:
            blockers.append({"check": "equipment", "type": tool.type,
                             "short_by": tool.required - max(free, 0)})
    funnel.append({"stage": "stock_and_equipment", "before": len(pool), "after": len(pool),
                   "eliminated": [], "checks": supply})
    return Decision(not blockers, tuple(selected), tuple(plain(blockers)), plain({
        "considered": len(candidates), "funnel": funnel,
        "selected": [
            {"worker_id": holder[i].id, "name": holder[i].name, "skill": slots[i],
             "road_km": distance.get(holder[i].id)} for i in sorted(holder)
        ],
        "blockers": blockers,
    }))
