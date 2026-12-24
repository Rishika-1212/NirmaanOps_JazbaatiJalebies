"""Stock ledger rules.

Every event becomes one or more ``Movement`` rows. A balance is always the sum of its movements.

* ``book``: what the records say is at the site
* ``verified``: the part of ``book`` backed by a photo, handshake or physical count
* ``in_transit``: dispatched to the site but not yet received
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from app.domain.common import ZERO, DomainError


class EventType(StrEnum):
    OPENING = "OPENING"
    RECEIPT = "RECEIPT"
    RECEIPT_VERIFIED = "RECEIPT_VERIFIED"
    VENDOR_RETURN = "VENDOR_RETURN"
    ISSUE = "ISSUE"
    ISSUE_RETURN = "ISSUE_RETURN"
    WASTAGE = "WASTAGE"
    TRANSFER_DISPATCH = "TRANSFER_DISPATCH"
    TRANSFER_RECEIPT = "TRANSFER_RECEIPT"
    COUNT_ADJUSTMENT = "COUNT_ADJUSTMENT"
    REVERSAL = "REVERSAL"


@dataclass(frozen=True, slots=True)
class Balance:
    book: Decimal = ZERO
    verified: Decimal = ZERO
    in_transit: Decimal = ZERO

    @property
    def usable(self) -> Decimal:
        """What planning may rely on."""
        return min(self.book, self.verified)


@dataclass(frozen=True, slots=True)
class Movement:
    site_id: object
    material_id: object
    event_type: EventType
    qty: Decimal
    book_delta: Decimal = ZERO
    verified_delta: Decimal = ZERO
    in_transit_delta: Decimal = ZERO


class NegativeStock(DomainError):
    def __init__(self, available: Decimal, requested: Decimal) -> None:
        super().__init__(
            "NEGATIVE_STOCK", "There is not enough stock for this entry.",
            available=available, requested=requested,
        )


_IN = {EventType.OPENING, EventType.RECEIPT, EventType.ISSUE_RETURN}
_OUT = {EventType.ISSUE, EventType.WASTAGE, EventType.VENDOR_RETURN}


def apply(balance: Balance, move: Movement) -> Balance:
    """Add a movement, refusing any result that could not exist physically."""
    after = Balance(
        balance.book + move.book_delta, balance.verified + move.verified_delta,
        balance.in_transit + move.in_transit_delta,
    )
    if after.book < 0 or after.verified < 0:
        raise NegativeStock(balance.book, move.qty)
    if after.in_transit < 0:
        raise DomainError(
            "MORE_THAN_DISPATCHED", "More was received than was sent.",
            in_transit=balance.in_transit, received=move.qty,
        )
    if after.verified > after.book:
        raise DomainError(
            "VERIFIED_EXCEEDS_BOOK", "More stock is verified than is on the books.",
            book=after.book, verified=after.verified,
        )
    return after


def plan(
    event: EventType, qty: Decimal, site_id: object, material_id: object, balance: Balance,
    *, verified: bool = False, to_site_id: object | None = None,
) -> list[Movement]:
    """Turn one event into movements. ``balance`` is the current balance at ``site_id``.

    Outgoing stock uses up verified stock first, so ``verified`` never overstates what is left.
    """
    if qty <= 0:
        raise DomainError("INVALID_QUANTITY", "Quantity must be more than zero.")

    def move(site: object, book: Decimal, ver: Decimal, transit: Decimal = ZERO) -> Movement:
        return Movement(site, material_id, event, qty, book, ver, transit)

    if event in _IN:
        moves = [move(site_id, qty, qty if verified else ZERO)]
    elif event in _OUT:
        moves = [move(site_id, -qty, -min(qty, balance.verified))]
    elif event is EventType.RECEIPT_VERIFIED:
        moves = [move(site_id, ZERO, qty)]
    elif event is EventType.TRANSFER_DISPATCH:
        if to_site_id is None or to_site_id == site_id:
            raise DomainError("INVALID_TRANSFER", "Choose a different destination site.")
        moves = [
            move(site_id, -qty, -min(qty, balance.verified)),
            move(to_site_id, ZERO, ZERO, qty),
        ]
    elif event is EventType.TRANSFER_RECEIPT:
        moves = [move(site_id, qty, qty if verified else ZERO, -qty)]
    else:
        raise DomainError("INVALID_EVENT", f"{event} needs its own function.")
    apply(balance, moves[0])
    return moves


def plan_count(
    site_id: object, material_id: object, balance: Balance, counted: Decimal
) -> Movement:
    """A physical count is the truth: book and verified both become the counted quantity."""
    if counted < 0:
        raise DomainError("INVALID_QUANTITY", "A count cannot be negative.")
    return Movement(
        site_id, material_id, EventType.COUNT_ADJUSTMENT, counted,
        counted - balance.book, counted - balance.verified,
    )


def plan_reversal(original: Sequence[Movement]) -> list[Movement]:
    if any(m.event_type is EventType.REVERSAL for m in original):
        raise DomainError("ALREADY_REVERSED", "A reversal cannot itself be reversed.")
    return [
        Movement(m.site_id, m.material_id, EventType.REVERSAL, m.qty,
                 -m.book_delta, -m.verified_delta, -m.in_transit_delta)
        for m in original
    ]


def check_variance_split(variance: Decimal, parts: Mapping[str, Decimal]) -> None:
    """Reasons given for a count variance must add up to it exactly."""
    total = sum(parts.values(), ZERO)
    if total != variance:
        raise DomainError(
            "SPLIT_MISMATCH", "The reasons must add up to the full difference.",
            variance=variance, split_total=total, unexplained=variance - total,
        )
