"""Stock entries, transfers and physical counts."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import Field

from app.application.command_router import command, query
from app.application.context import Ctx, Done
from app.application.errors import conflict, invalid
from app.application.ports import Page, Row
from app.application.principal import ALL, ENGINEERS, STORE
from app.application.schemas import PageParams, Qty, QtyOrZero, SignedQty, Strict, Text, Unit
from app.domain import inventory as inv
from app.domain.common import DomainError, q
from app.domain.inventory import EventType
from app.domain.units import to_base


class StockLine(Strict):
    material_id: UUID
    qty: Qty
    unit: Unit


class IssueCreate(StockLine):
    site_id: UUID
    # Several tasks may share one issue; variance is then judged for them together.
    task_ids: Annotated[list[UUID], Field(max_length=20)] = []
    reason: Text | None = None


class EventRef(Strict):
    event_id: UUID
    reason: Text


class TransferCreate(StockLine):
    from_site_id: UUID
    to_site_id: UUID


class TransferReceive(Strict):
    transfer_id: UUID
    qty: Qty  # in the material's stock unit
    handshake_id: UUID | None = None


class CountCreate(Strict):
    site_id: UUID
    material_id: UUID
    counted: QtyOrZero
    unit: Unit


Reason = Literal["WASTAGE", "UNRECORDED_ISSUE", "UNRECORDED_RECEIPT", "ENTRY_ERROR", "UNEXPLAINED"]


class CountDecision(Strict):
    count_id: UUID
    split: dict[Reason, SignedQty] = {}


class CountRef(Strict):
    count_id: UUID
    reason: Text | None = None


async def base_qty(ctx: Ctx, material_id: UUID, qty: Decimal, unit: str) -> tuple[Decimal, Row]:
    """Convert to the material's stock unit, asking when the pack size is not known."""
    material = await ctx.ref("materials", material_id)
    return stock_qty(qty, unit, material), material


def stock_qty(qty: Decimal, unit: str, material: Row) -> Decimal:
    """Rounded once, here, to the three places the ledger stores. Rounding a movement and a
    balance separately could leave them 0.001 apart."""
    value = q(to_base(qty, unit, material["unit"], material["pack_size"]).value, 3)
    if value <= 0:
        raise DomainError("INVALID_QUANTITY", "Quantity must be more than zero.")
    return value


def _balance(row: Row) -> inv.Balance:
    return inv.Balance(row["book"], row["verified"], row["in_transit"])


class StockWriter:
    """Holds the row locks for one command and keeps ledger and balances in step.

    All pairs a command will touch are locked up front, in one fixed order.
    """

    def __init__(self, ctx: Ctx, rows: dict[tuple[UUID, UUID], Row]) -> None:
        self.ctx = ctx
        self.rows = rows

    @classmethod
    async def lock(cls, ctx: Ctx, pairs: Iterable[tuple[UUID, UUID]]) -> StockWriter:
        return cls(ctx, await ctx.tx.lock_balances(pairs))

    def balance(self, site_id: UUID, material_id: UUID) -> inv.Balance:
        return _balance(self.rows[(site_id, material_id)])

    async def post(
        self, event: EventType, qty: Decimal, site_id: UUID, material_id: UUID, *,
        verified: bool = False, to_site_id: UUID | None = None, **meta: Any,
    ) -> UUID:
        moves = inv.plan(event, qty, site_id, material_id, self.balance(site_id, material_id),
                         verified=verified, to_site_id=to_site_id)
        return await self.write(moves, **meta)

    async def write(
        self, moves: Sequence[inv.Movement], *, ref_type: str | None = None,
        ref_id: UUID | None = None, task_ids: Sequence[UUID] = (), reason: str | None = None,
        reversal_of: UUID | None = None,
    ) -> UUID:
        event_id = uuid4()
        for m in moves:
            key: Any = (m.site_id, m.material_id)
            after = inv.apply(_balance(self.rows[key]), m)
            self.rows[key] = await self.ctx.tx.update(
                "stock_balances", self.rows[key]["id"], book=after.book, verified=after.verified,
                in_transit=after.in_transit,
            )
            await self.ctx.tx.insert(
                "stock_ledger", event_id=event_id, event_type=m.event_type.value,
                site_id=m.site_id, material_id=m.material_id, qty=m.qty, book_delta=m.book_delta,
                verified_delta=m.verified_delta, in_transit_delta=m.in_transit_delta,
                ref_type=ref_type, ref_id=ref_id, task_ids=list(task_ids), reason=reason,
                reversal_of=reversal_of, actor_id=self.ctx.principal.user_id,
                occurred_at=self.ctx.occurred_at,
            )
        return event_id


async def _manual(ctx: Ctx, p: IssueCreate, event: EventType) -> Done:
    await ctx.ref("sites", p.site_id)
    for task_id in p.task_ids:
        task = await ctx.ref("tasks", task_id)
        if task["site_id"] != p.site_id:
            raise invalid("task_ids", "a task is at a different site")
    qty, _ = await base_qty(ctx, p.material_id, p.qty, p.unit)
    writer = await StockWriter.lock(ctx, [(p.site_id, p.material_id)])
    # Material coming back was already counted out, so it is as trusted as a fresh look at it.
    event_id = await writer.post(
        event, qty, p.site_id, p.material_id, verified=event is EventType.ISSUE_RETURN,
        task_ids=p.task_ids, reason=p.reason,
    )
    row = writer.rows[(p.site_id, p.material_id)]
    body = {"event_id": event_id, "event_type": event.value, "qty": qty, "site_id": p.site_id,
            "material_id": p.material_id, "task_ids": p.task_ids, "balance": _show(row)}
    await ctx.record("stock_event", event_id, body, site_id=p.site_id)
    return Done(body, 201)


def _show(row: Row) -> Row:
    keys = ("site_id", "material_id", "book", "verified", "in_transit")
    return {**{k: row[k] for k in keys}, "usable": _balance(row).usable}


@command("stock.issue", IssueCreate, STORE, draftable=True)
async def issue(ctx: Ctx, p: IssueCreate) -> Done:
    return await _manual(ctx, p, EventType.ISSUE)


@command("stock.return", IssueCreate, STORE, draftable=True)
async def return_issue(ctx: Ctx, p: IssueCreate) -> Done:
    return await _manual(ctx, p, EventType.ISSUE_RETURN)


@command("stock.wastage", IssueCreate, STORE, draftable=True)
async def wastage(ctx: Ctx, p: IssueCreate) -> Done:
    if not p.reason:
        raise invalid("reason", "is needed for wastage")
    return await _manual(ctx, p, EventType.WASTAGE)


@command("stock.vendor_return", IssueCreate, STORE, draftable=True)
async def vendor_return(ctx: Ctx, p: IssueCreate) -> Done:
    return await _manual(ctx, p, EventType.VENDOR_RETURN)


@command("stock.reverse", EventRef, ENGINEERS)
async def reverse(ctx: Ctx, p: EventRef) -> Done:
    """Undo a manual entry by adding its opposite. Ledger rows are never edited."""
    rows = await ctx.tx.find("stock_ledger", {"event_id": p.event_id})
    if not rows:
        await ctx.ref("stock_ledger", p.event_id)
    for row in rows:
        await ctx.ref("sites", row["site_id"])
    if rows[0]["ref_type"] is not None:
        raise conflict("NOT_REVERSIBLE", "Correct this from the receipt, transfer or count.")
    writer = await StockWriter.lock(ctx, [(r["site_id"], r["material_id"]) for r in rows])
    if await ctx.tx.count("stock_ledger", {"reversal_of": p.event_id}):  # after taking the lock
        raise conflict("ALREADY_REVERSED", "This entry was already reversed.")
    moves = inv.plan_reversal([
        inv.Movement(r["site_id"], r["material_id"], EventType(r["event_type"]), r["qty"],
                     r["book_delta"], r["verified_delta"], r["in_transit_delta"]) for r in rows
    ])
    event_id = await writer.write(moves, reason=p.reason, reversal_of=p.event_id,
                                  task_ids=rows[0]["task_ids"])
    body = {"event_id": event_id, "reversal_of": p.event_id, "reason": p.reason,
            "balances": [_show(r) for r in writer.rows.values()]}
    await ctx.record("stock_event", event_id, body, site_id=rows[0]["site_id"])
    return Done(body, 201)


@command("transfer.create", TransferCreate, STORE, draftable=True)
async def create_transfer(ctx: Ctx, p: TransferCreate) -> Done:
    await ctx.ref("sites", p.from_site_id)
    # The sender may not manage the destination, so only the tenant is checked there.
    if await ctx.tx.get("sites", p.to_site_id) is None:
        await ctx.ref("sites", p.to_site_id)
    qty, _ = await base_qty(ctx, p.material_id, p.qty, p.unit)
    transfer = await ctx.tx.insert(
        "transfers", from_site_id=p.from_site_id, to_site_id=p.to_site_id,
        material_id=p.material_id, qty=qty, created_by=ctx.principal.user_id,
    )
    writer = await StockWriter.lock(ctx, [(p.from_site_id, p.material_id),
                                          (p.to_site_id, p.material_id)])
    await writer.post(EventType.TRANSFER_DISPATCH, qty, p.from_site_id, p.material_id,
                      to_site_id=p.to_site_id, ref_type="transfer", ref_id=transfer["id"])
    await ctx.record("transfer", transfer["id"], transfer, site_id=p.from_site_id)
    return Done(transfer, 201)


async def handshake_ok(ctx: Ctx, handshake_id: UUID | None, purpose: str, ref_id: UUID) -> bool:
    if handshake_id is None:
        return False
    row = await ctx.ref("handshakes", handshake_id)
    if (row["status"], row["purpose"], row["ref_id"]) != ("VERIFIED", purpose, ref_id):
        raise conflict("HANDSHAKE_NOT_VERIFIED", "This handover has not been confirmed.")
    return True


@command("transfer.receive", TransferReceive, STORE, draftable=True)
async def receive_transfer(ctx: Ctx, p: TransferReceive) -> Done:
    before = await ctx.ref("transfers", p.transfer_id, lock=True)
    await ctx.ref("sites", before["to_site_id"])
    if before["status"] == "RECEIVED":
        raise conflict("ALREADY_RECEIVED", "This transfer was already received in full.")
    if before["received_qty"] + p.qty > before["qty"]:
        raise conflict("MORE_THAN_SENT", "More was received than was sent. Check the quantity.")
    verified = await handshake_ok(ctx, p.handshake_id, "TRANSFER", p.transfer_id)
    writer = await StockWriter.lock(ctx, [(before["to_site_id"], before["material_id"])])
    await writer.post(EventType.TRANSFER_RECEIPT, p.qty, before["to_site_id"],
                      before["material_id"], verified=verified, ref_type="transfer",
                      ref_id=before["id"])
    received = before["received_qty"] + p.qty
    after = await ctx.tx.update(
        "transfers", before["id"], received_qty=received,
        status="RECEIVED" if received == before["qty"] else "PARTIAL",
    )
    await ctx.record("transfer", before["id"], after, before=before, site_id=before["to_site_id"])
    return Done(after)


@command("count.create", CountCreate, STORE, draftable=True)
async def create_count(ctx: Ctx, p: CountCreate) -> Done:
    await ctx.ref("sites", p.site_id)
    counted = p.counted
    if counted:
        counted, _ = await base_qty(ctx, p.material_id, p.counted, p.unit)
    else:
        await ctx.ref("materials", p.material_id)
    row = (await ctx.tx.lock_balances([(p.site_id, p.material_id)]))[(p.site_id, p.material_id)]
    count = await ctx.tx.insert(
        "stock_counts", site_id=p.site_id, material_id=p.material_id, counted=counted,
        book_at_count=row["book"], variance=counted - row["book"],
        created_by=ctx.principal.user_id,
    )
    await ctx.record("stock_count", count["id"], count, site_id=p.site_id)
    return Done(count, 201)


@command("count.approve", CountDecision, ENGINEERS)
async def approve_count(ctx: Ctx, p: CountDecision) -> Done:
    before = await ctx.ref("stock_counts", p.count_id, lock=True)
    if before["status"] != "SUBMITTED":
        raise conflict("ALREADY_DECIDED", "This count was already decided.")
    override = await ctx.check_not_own_work(before["created_by"])
    pair = (before["site_id"], before["material_id"])
    writer = await StockWriter.lock(ctx, [pair])
    if writer.rows[pair]["book"] != before["book_at_count"]:
        raise conflict("STOCK_CHANGED", "Stock moved after this count. Please count again.")
    split: dict[str, Decimal] = {str(k): v for k, v in p.split.items()} or {
        "UNEXPLAINED": before["variance"]}
    inv.check_variance_split(before["variance"], split)
    await writer.write([inv.plan_count(*pair, writer.balance(*pair), before["counted"])],
                       ref_type="stock_count", ref_id=before["id"])
    after = await ctx.tx.update(
        "stock_counts", before["id"], status="APPROVED", split=split,
        decided_by=ctx.principal.user_id, decided_at=ctx.now,
    )
    await ctx.record("stock_count", before["id"], {**after, "sod_override": override},
                     before=before, site_id=before["site_id"])
    return Done(after)


@command("count.reject", CountRef, ENGINEERS)
async def reject_count(ctx: Ctx, p: CountRef) -> Done:
    before = await ctx.ref("stock_counts", p.count_id, lock=True)
    if before["status"] != "SUBMITTED":
        raise conflict("ALREADY_DECIDED", "This count was already decided.")
    after = await ctx.tx.update("stock_counts", before["id"], status="REJECTED",
                                decided_by=ctx.principal.user_id, decided_at=ctx.now)
    await ctx.record("stock_count", before["id"], {**after, "reason": p.reason}, before=before,
                     site_id=before["site_id"])
    return Done(after)


@query(ALL)
async def balances(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                   material_id: UUID | None = None) -> Page:
    found = await ctx.page("stock_balances", {**ctx.scope(site_id), "material_id": material_id},
                           page)
    return Page([_show(r) for r in found.items], found.next_cursor)


@query(ALL)
async def ledger(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                 material_id: UUID | None = None) -> Page:
    return await ctx.page("stock_ledger", {**ctx.scope(site_id), "material_id": material_id}, page)


@query(ALL)
async def transfers(ctx: Ctx, page: PageParams, direction: str = "in",
                    site_id: UUID | None = None, status: str | None = None) -> Page:
    column = "to_site_id" if direction == "in" else "from_site_id"
    return await ctx.page("transfers", {**ctx.scope(site_id, column), "status": status}, page)


@query(ALL)
async def counts(ctx: Ctx, page: PageParams, site_id: UUID | None = None,
                 status: str | None = None) -> Page:
    return await ctx.page("stock_counts", {**ctx.scope(site_id), "status": status}, page)
