"""Unit conversion. Pack sizes are never assumed: a missing one raises a clarification."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.domain.common import Amount, ClarificationNeeded, DomainError, dec, trace

BRASS_VOLUME_M3 = Decimal("2.8317")
BRASS_AREA_M2 = Decimal("9.2903")
SQFT_M2 = Decimal("0.092903")
CFT_M3 = Decimal("0.0283168")
FT_M = Decimal("0.3048")
REBAR_DIVISOR = Decimal("162.2")

# unit -> (dimension, factor to the dimension's base unit)
UNITS: dict[str, tuple[str, Decimal]] = {
    "g": ("kg", Decimal("0.001")), "kg": ("kg", Decimal(1)), "quintal": ("kg", Decimal(100)),
    "tonne": ("kg", Decimal(1000)),
    "l": ("m3", Decimal("0.001")), "m3": ("m3", Decimal(1)), "cft": ("m3", CFT_M3),
    "brass_vol": ("m3", BRASS_VOLUME_M3),
    "m2": ("m2", Decimal(1)), "sqft": ("m2", SQFT_M2), "brass_area": ("m2", BRASS_AREA_M2),
    "mm": ("m", Decimal("0.001")), "m": ("m", Decimal(1)), "ft": ("m", FT_M),
    "nos": ("nos", Decimal(1)),
}
ALIASES = {
    "kgs": "kg", "kilo": "kg", "gram": "g", "mt": "tonne", "ton": "tonne", "tonnes": "tonne",
    "cum": "m3", "cu.m": "m3", "m³": "m3", "cubic meter": "m3", "cu.ft": "cft",
    "sqm": "m2", "m²": "m2", "sq ft": "sqft", "sq.ft": "sqft", "sft": "sqft",
    "piece": "nos", "pieces": "nos", "pcs": "nos", "no": "nos", "litre": "l", "liter": "l",
    "ltr": "l", "feet": "ft", "meter": "m", "metre": "m",
}
PACKS = {"bag", "bags", "gunny", "bori", "goni", "box", "bundle", "roll", "drum", "can"}
STOCK_UNITS = ("kg", "m3", "m2", "m", "nos")


def normalise_unit(unit: str) -> str:
    key = " ".join(unit.strip().lower().split())
    return ALIASES.get(key, key)


def to_base(
    qty: Decimal, unit: str, base_unit: str, pack_size: Decimal | None = None
) -> Amount:
    """Convert ``qty`` to the material's stock unit.

    ``pack_size`` is base units per bag, box or bundle. "40 kg" of cement is 40 kg; it is never
    read as a bag, and a bag is never assumed to weigh 50 kg.
    """
    qty, name = dec(qty), normalise_unit(unit)
    if name in PACKS:
        if pack_size is None:
            raise ClarificationNeeded(
                "PACK_SIZE_MISSING", f"How many {base_unit} are in one {name.removesuffix('s')}?",
                unit=name, base_unit=base_unit,
            )
        if pack_size <= 0:
            raise DomainError("INVALID_PACK_SIZE", "Pack size must be more than zero.")
        factor = pack_size
    else:
        if name == "brass":
            # The word covers a volume and an area; the material's own unit settles which.
            brass = {"m3": "brass_vol", "m2": "brass_area"}
            if base_unit not in brass:
                raise ClarificationNeeded(
                    "AMBIGUOUS_UNIT", "Is that brass by volume or by area?", unit=name
                )
            name = brass[base_unit]
        if name not in UNITS:
            raise ClarificationNeeded("UNKNOWN_UNIT", f'What does the unit "{unit}" mean?',
                                      unit=unit)
        dimension, factor = UNITS[name]
        if dimension != base_unit:
            raise ClarificationNeeded(
                "UNIT_MISMATCH", f"This material is counted in {base_unit}, not {unit}.",
                unit=unit, base_unit=base_unit,
            )
    value = qty * factor
    return Amount(value, trace(
        "qty * factor", {"qty": qty, "unit": name, "factor": factor}, value, unit=base_unit
    ))


@dataclass(frozen=True, slots=True)
class RebarSpec:
    diameter_mm: Decimal
    length_m: Decimal


def rebar_weight_kg(spec: RebarSpec) -> Amount:
    if spec.diameter_mm <= 0 or spec.length_m < 0:
        raise DomainError("INVALID_REBAR", "Bar diameter must be positive and length not negative.")
    value = spec.diameter_mm**2 / REBAR_DIVISOR * spec.length_m
    return Amount(value, trace(
        "(d^2 / 162.2) * L", {"d_mm": spec.diameter_mm, "L_m": spec.length_m}, value, unit="kg"
    ))
