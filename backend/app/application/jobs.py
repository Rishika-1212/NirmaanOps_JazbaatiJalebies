"""Background work. Every job is safe to run twice, because queues deliver at least once."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any
from uuid import UUID

from app.application import buying, engineering, exports, insights, media, review, whatsapp
from app.application.command_router import Application
from app.application.context import Ctx
from app.application.conversations import check_draft
from app.application.errors import AppError
from app.application.invariants import check_invariants
from app.application.principal import Principal
from app.domain import pricing
from app.domain.common import DomainError, median

UPLOAD_GRACE = timedelta(hours=1)
OUTBOX_KEEP = timedelta(days=7)
SESSION_KEEP = timedelta(days=30)


@asynccontextmanager
async def system(app: Application, org_id: UUID, job: str) -> AsyncIterator[Ctx]:
    now = app.clock()
    async with app.services.db.tenant(org_id) as tx:
        yield Ctx(tx, Principal.system(org_id), app.services, now, now, job, "system")


# ---- documents

async def extract_document(app: Application, org_id: UUID, media_id: UUID) -> str:
    """Read an uploaded bill or challan and leave a draft for its uploader to check."""
    async with system(app, org_id, "extract_document") as ctx:
        row = await ctx.tx.get("media_assets", media_id)
        if row is None or row["kind"] != "DOCUMENT" or row["status"] != "READY":
            return "SKIPPED"
        user = await ctx.tx.get("users", row["created_by"])
    content = await app.services.files.read(row["storage_key"])
    if content is None or user is None:
        return "SKIPPED"
    result = await app.services.ai.extract_document(content, row["mime"])
    if not result.command:
        return "NOTHING_FOUND"
    payload = {**result.payload, "media_id": str(media_id)} if (
        result.command == "bill.create") else result.payload
    owner = Principal(user["id"], org_id, user["full_name"], user["role"],
                      tuple(user["site_scope_ids"]))
    try:
        check_draft(result.command, payload, owner)
    except AppError:
        return "NOT_USABLE"
    async with system(app, org_id, "extract_document") as ctx:
        # The draft's id is tied to the file, so a second run cannot add another draft.
        if not await ctx.tx.try_lock(f"extract:{media_id}") or await ctx.tx.get(
            "pending_actions", media_id):
            return "SKIPPED"
        draft = await ctx.tx.insert(
            "pending_actions", id=media_id, command=result.command, payload=payload,
            channel="web_form", summary=result.reply_text[:500], created_by=user["id"],
            expires_at=ctx.now + timedelta(days=1))
        await ctx.record("pending_action", draft["id"], {"status": "PENDING"})
    return "DRAFTED"


async def match_evidence(app: Application, org_id: UUID, link_id: UUID) -> str:
    """A new photo of a delivery verifies its receipt. A repeated photo asks for a review."""
    async with system(app, org_id, "match_evidence") as ctx:
        link = await ctx.tx.get("evidence_links", link_id)
        if link is None:
            return "SKIPPED"
        fresh = await media.check_reuse(ctx, link)
        if not fresh or link["entity_type"] != "receipt":
            return "CHECKED"
        receipt = await ctx.tx.get("receipts", link["entity_id"])
        if receipt is None or receipt["status"] == "VERIFIED":
            return "CHECKED"
        await buying.verify_receipt(ctx, buying.ReceiptRef(receipt_id=receipt["id"]))
        return "VERIFIED"


# ---- rules

async def detect_price(app: Application, org_id: UUID, bill_id: UUID) -> str:
    async with system(app, org_id, "detect_price") as ctx:
        bill = await ctx.tx.get("bills", bill_id)
        if bill is None or bill["status"] != "SUBMITTED":
            return "SKIPPED"
        await buying.check_bill(ctx, bill, await ctx.tx.find("bill_lines", {"bill_id": bill_id}))
        return "CHECKED"


async def check_engineering(app: Application, org_id: UUID, task_id: UUID) -> str:
    async with system(app, org_id, "check_engineering") as ctx:
        try:
            await engineering.check_task(ctx, task_id)
        except (AppError, DomainError):
            return "NOT_READY"  # no approved spec or measurements yet
        return "CHECKED"


async def check_productivity(app: Application, org_id: UUID, task_id: UUID) -> str:
    async with system(app, org_id, "check_productivity") as ctx:
        await engineering.check_productivity(ctx, task_id)
        return "CHECKED"


async def correlate_risk(app: Application, org_id: UUID) -> int:
    async with system(app, org_id, "correlate_risk") as ctx:
        keys = {s["correlation_key"] for s in await ctx.tx.find("risk_signals",
                                                                {"status": "OPEN"})}
        for key in sorted(keys):
            await review.correlate(ctx, key)
        return len(keys)


async def refresh_baselines(app: Application, org_id: UUID) -> int:
    """Store today's 30-day median for each material, for trend screens."""
    async with system(app, org_id, "refresh_baselines") as ctx:
        bills = await ctx.tx.find("bills", {
            "status": "APPROVED", "invoice_date__lte": ctx.today,
            "invoice_date__gte": ctx.today - timedelta(days=pricing.WINDOW_DAYS)})
        rates: dict[UUID, list[Any]] = {}
        for line in await ctx.tx.find("bill_lines", {"bill_id__in": [b["id"] for b in bills]}):
            rates.setdefault(line["material_id"], []).append(line["rate"])
        await ctx.tx.delete("price_baselines", {})
        for material_id, values in rates.items():
            await ctx.tx.insert(
                "price_baselines", material_id=material_id, points=len(values), as_of=ctx.today,
                median_rate=median(values) if len(values) >= pricing.MIN_POINTS else None)
        return len(rates)


async def verify_balances(app: Application, org_id: UUID) -> bool:
    async with system(app, org_id, "verify_balances") as ctx:
        return bool((await check_invariants(ctx))["ok"])


async def expire_actions(app: Application, org_id: UUID) -> int:
    async with system(app, org_id, "expire_actions") as ctx:
        rows = await ctx.tx.find("pending_actions", {
            "status": "PENDING", "expires_at__lte": ctx.now}, limit=500, lock=True,
            skip_locked=True)
        for row in rows:
            await ctx.tx.update("pending_actions", row["id"], status="EXPIRED", decided_at=ctx.now)
            await ctx.record("pending_action", row["id"], {"status": "EXPIRED"},
                             before={"status": "PENDING"})
        return len(rows)


# ---- exports and housekeeping

async def build_tally_xml(app: Application, org_id: UUID, export_id: UUID) -> str:
    async with system(app, org_id, "build_tally_xml") as ctx:
        await exports.build_export(ctx, export_id)
        return "DONE"


async def build_brief(app: Application, org_id: UUID) -> int:
    async with system(app, org_id, "build_brief") as ctx:
        return await insights.save_briefs(ctx)


async def send_whatsapp(app: Application, org_id: UUID, message_id: UUID) -> str:
    return await whatsapp.send_queued(app, org_id, message_id)


async def purge_uploads(app: Application, org_id: UUID) -> int:
    """Remove uploads that were started but never finished."""
    async with system(app, org_id, "purge_uploads") as ctx:
        rows = await ctx.tx.find("media_assets", {
            "status": "UPLOADING", "expires_at__lte": ctx.now - UPLOAD_GRACE}, limit=500,
            lock=True, skip_locked=True)
        for row in rows:
            await app.services.files.delete(row["storage_key"])
            await ctx.tx.update("media_assets", row["id"], status="ABANDONED")
        return len(rows)


async def purge_expired(app: Application, org_id: UUID) -> int:
    """Delete rows kept only for a limited time. Audit and stock history are never deleted."""
    async with system(app, org_id, "purge_expired") as ctx:
        removed = await ctx.tx.delete("idempotency_keys", {"expires_at__lte": ctx.now})
        removed += await ctx.tx.delete("outbox_events", {
            "published_at__lte": ctx.now - OUTBOX_KEEP})
        old = [s["id"] for s in await ctx.tx.find("auth_sessions", {
            "expires_at__lte": ctx.now - SESSION_KEEP}, limit=1000)]
        if old:
            removed += await ctx.tx.delete("refresh_tokens", {"session_id__in": old})
            removed += await ctx.tx.delete("auth_sessions", {"id__in": old})
        return removed


# ---- outbox

# event type -> jobs to start for the changed record
FOLLOW_UPS: dict[str, tuple[str, ...]] = {
    "media.ready": ("extract_document",),
    "evidence.link": ("match_evidence",),
    "bill.create": ("detect_price",),
    "whatsapp.queue": ("send_whatsapp",),
    "tally.export": ("build_tally_xml",),
}
RELAY_BATCH = 200


async def relay_outbox(app: Application, org_id: UUID, publish: Any, enqueue: Any) -> int:
    """Announce saved changes and start their follow-up jobs.

    A row is marked only after both succeed. If this stops half way the row is sent again, which
    is why jobs must tolerate repeats.
    """
    async with system(app, org_id, "relay") as ctx:
        rows = await ctx.tx.find("outbox_events", {"published_at": None}, limit=RELAY_BATCH,
                                 lock=True, skip_locked=True)
        for row in rows:
            await publish(org_id, {"event_type": row["event_type"],
                                   "resource_type": row["resource_type"],
                                   "resource_id": str(row["resource_id"]),
                                   "site_id": str(row["site_id"]) if row["site_id"] else None})
            for job in FOLLOW_UPS.get(row["event_type"], ()):
                enqueue(job, str(org_id), str(row["resource_id"]))
            for job, task_id in await _task_jobs(ctx, row):
                enqueue(job, str(org_id), str(task_id))
            await ctx.tx.update("outbox_events", row["id"], published_at=ctx.now)
        return len(rows)


async def _task_jobs(ctx: Ctx, row: dict[str, Any]) -> list[tuple[str, UUID]]:
    if row["event_type"] == "progress.create":
        log = await ctx.tx.get("progress_logs", row["resource_id"])
        if log and log["task_id"]:
            return [("check_engineering", log["task_id"]), ("check_productivity", log["task_id"])]
    if row["event_type"] == "task.update":
        return [("check_engineering", row["resource_id"])]
    if row["resource_type"] == "stock_event":
        tasks = {t for x in await ctx.tx.find("stock_ledger", {"event_id": row["resource_id"]})
                 for t in x["task_ids"]}
        return [("check_engineering", t) for t in tasks]
    return []


