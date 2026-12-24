"""Three-way comparison: physical count vs challan vs purchase order.

The physical count is the only quantity that may enter stock. The challan and PO
can raise a discrepancy; they can never fill in or replace the count.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Final, Literal

from pydantic import Field

from app.conversation.dtos import BrassBasis, ExactDecimal, StrictModel, UnitCode

_TO_BASE: Final[dict[UnitCode, tuple[UnitCode, Decimal]]] = {
    UnitCode.KG: (UnitCode.KG, Decimal(1)),
    UnitCode.QUINTAL: (UnitCode.KG, Decimal(100)),
    UnitCode.TONNE: (UnitCode.KG, Decimal(1000)),
}
_HUNDRED: Final = Decimal(100)


class Measure(StrictModel):
    material_id: str
    value: ExactDecimal = Field(ge=0)
    unit: UnitCode
    pack_size_kg: ExactDecimal | None = Field(default=None, gt=0)
    brass_basis: BrassBasis | None = None


class PurchaseOrderLine(StrictModel):
    ordered: Measure
    already_received: ExactDecimal = Field(default=Decimal(0), ge=0)


class Discrepancy(StrEnum):
    COUNT_MISSING = "COUNT_MISSING"
    CHALLAN_MISSING = "CHALLAN_MISSING"
    PO_MISSING = "PO_MISSING"
    MATERIAL_DIFFERS_FROM_CHALLAN = "MATERIAL_DIFFERS_FROM_CHALLAN"
    MATERIAL_DIFFERS_FROM_PO = "MATERIAL_DIFFERS_FROM_PO"
    PACK_DIFFERS_FROM_CHALLAN = "PACK_DIFFERS_FROM_CHALLAN"
    PACK_DIFFERS_FROM_PO = "PACK_DIFFERS_FROM_PO"
    UNITS_NOT_COMPARABLE_CHALLAN = "UNITS_NOT_COMPARABLE_CHALLAN"
    UNITS_NOT_COMPARABLE_PO = "UNITS_NOT_COMPARABLE_PO"
    SHORT_AGAINST_CHALLAN = "SHORT_AGAINST_CHALLAN"
    EXCESS_AGAINST_CHALLAN = "EXCESS_AGAINST_CHALLAN"
    EXCEEDS_PO_BALANCE = "EXCEEDS_PO_BALANCE"


class Difference(StrictModel):
    kind: Discrepancy
    amount: ExactDecimal | None = None
    unit: UnitCode | None = None


class ThreeWayResult(StrictModel):
    """``stock_quantity`` is None until somebody has physically counted."""

    stock_quantity: Measure | None
    differences: tuple[Difference, ...]
    requires_confirmation: Literal[True] = True

    @property
    def matches(self) -> bool:
        return not self.differences


def _in_base(measure: Measure) -> tuple[UnitCode, Decimal]:
    if measure.unit is UnitCode.BAG and measure.pack_size_kg is not None:
        return UnitCode.KG, measure.value * measure.pack_size_kg
    if measure.unit is UnitCode.BRASS and measure.brass_basis is not None:
        return UnitCode(measure.brass_basis.value), measure.value * _HUNDRED
    base, factor = _TO_BASE.get(measure.unit, (measure.unit, Decimal(1)))
    return base, measure.value * factor


def _gap(left: Measure, right: Measure) -> tuple[Decimal, UnitCode] | None:
    """``left - right`` in a shared unit, or None if they cannot be compared."""
    if (
        left.unit is right.unit
        and left.pack_size_kg == right.pack_size_kg
        and (left.brass_basis == right.brass_basis)
    ):
        return left.value - right.value, left.unit
    left_unit, left_value = _in_base(left)
    right_unit, right_value = _in_base(right)
    return (left_value - right_value, left_unit) if left_unit is right_unit else None


def _packs_differ(left: Measure, right: Measure) -> bool:
    return (
        left.pack_size_kg is not None
        and right.pack_size_kg is not None
        and left.pack_size_kg != right.pack_size_kg
    )


def compare_three_way(
    *,
    counted: Measure | None,
    challan: Measure | None,
    purchase_order: PurchaseOrderLine | None,
) -> ThreeWayResult:
    found: list[Difference] = []

    def note(kind: Discrepancy, gap: tuple[Decimal, UnitCode] | None = None) -> None:
        found.append(
            Difference(kind=kind, amount=abs(gap[0]) if gap else None, unit=gap[1] if gap else None)
        )

    if challan is None:
        note(Discrepancy.CHALLAN_MISSING)
    if purchase_order is None:
        note(Discrepancy.PO_MISSING)
    if counted is None:
        note(Discrepancy.COUNT_MISSING)
        return ThreeWayResult(stock_quantity=None, differences=tuple(found))

    if challan is not None:
        if challan.material_id != counted.material_id:
            note(Discrepancy.MATERIAL_DIFFERS_FROM_CHALLAN)
        else:
            if _packs_differ(counted, challan):
                note(Discrepancy.PACK_DIFFERS_FROM_CHALLAN)
            gap = _gap(counted, challan)
            if gap is None:
                note(Discrepancy.UNITS_NOT_COMPARABLE_CHALLAN)
            elif gap[0] < 0:
                note(Discrepancy.SHORT_AGAINST_CHALLAN, gap)
            elif gap[0] > 0:
                note(Discrepancy.EXCESS_AGAINST_CHALLAN, gap)

    if purchase_order is not None:
        ordered = purchase_order.ordered
        if ordered.material_id != counted.material_id:
            note(Discrepancy.MATERIAL_DIFFERS_FROM_PO)
        else:
            if _packs_differ(counted, ordered):
                note(Discrepancy.PACK_DIFFERS_FROM_PO)
            left = max(ordered.value - purchase_order.already_received, Decimal(0))
            gap = _gap(counted, ordered.model_copy(update={"value": left}))
            if gap is None:
                note(Discrepancy.UNITS_NOT_COMPARABLE_PO)
            elif gap[0] > 0:
                note(Discrepancy.EXCEEDS_PO_BALANCE, gap)
    return ThreeWayResult(stock_quantity=counted, differences=tuple(found))
