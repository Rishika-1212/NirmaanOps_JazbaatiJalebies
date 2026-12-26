"""Photo, voice and document uploads, and what they are evidence of."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field

from app.application.command_router import Application, Outcome, command, query
from app.application.context import Ctx, Done
from app.application.errors import AppError, conflict, invalid, not_found
from app.application.ports import Page, Row
from app.application.principal import ALL, Principal
from app.application.review import raise_signal
from app.application.schemas import CommandEnvelope, PageParams, Strict
from app.domain.risk import correlation_key

UPLOAD_TTL = timedelta(minutes=10)
MAX_BYTES = 15 * 1024 * 1024
PHASH_LIMIT = 5  # differing bits out of 64 at which two photos count as the same picture
MIMES: dict[str, set[str]] = {
    "PHOTO": {"image/jpeg", "image/png", "image/webp"},
    "DOCUMENT": {"image/jpeg", "image/png", "image/webp", "application/pdf"},
    "AUDIO": {"audio/ogg", "audio/webm", "audio/mpeg", "audio/mp4", "audio/wav"},
}
SAME_MIME = {"audio/x-wav": "audio/wav", "video/webm": "audio/webm", "audio/x-m4a": "audio/mp4",
             "video/mp4": "audio/mp4", "application/ogg": "audio/ogg"}
LINKABLE = {"receipt": "receipts", "bill": "bills", "progress_log": "progress_logs",
            "stock_count": "stock_counts", "transfer": "transfers", "site": "sites"}


class UploadCreate(Strict):
    kind: Literal["PHOTO", "DOCUMENT", "AUDIO"]
    mime: str
    size: Annotated[int, Field(ge=1, le=MAX_BYTES)]
    site_id: UUID | None = None


class UploadFinish(Strict):
    media_id: UUID
    sha256: str
    size: int
    phash: str | None = None


class EvidenceCreate(Strict):
    media_id: UUID
    entity_type: Literal["receipt", "bill", "progress_log", "stock_count", "transfer", "site"]
    entity_id: UUID


@command("media.create", UploadCreate, ALL)
async def create_upload(ctx: Ctx, p: UploadCreate) -> Done:
    if p.mime not in MIMES[p.kind]:
        raise invalid("mime", f"is not accepted for {p.kind.lower()} uploads")
    if p.site_id:
        await ctx.ref("sites", p.site_id)
    id = uuid4()
    row = await ctx.tx.insert(
        "media_assets", id=id, kind=p.kind, mime=p.mime, size=p.size, site_id=p.site_id,
        storage_key=f"{ctx.principal.org_id}/{id}", expires_at=ctx.now + UPLOAD_TTL,
        created_by=ctx.principal.user_id)
    await ctx.record("media", id, {"kind": p.kind, "mime": p.mime}, site_id=p.site_id)
    return Done(row, 201)


@command("media.finish", UploadFinish, ALL)
async def finish_upload(ctx: Ctx, p: UploadFinish) -> Done:
    before = await _own(ctx, p.media_id, lock=True)
    if before["status"] == "READY":
        return Done(before)
    after = await ctx.tx.update("media_assets", p.media_id, status="READY", sha256=p.sha256,
                                size=p.size, phash=p.phash, expires_at=None)
    await ctx.record("media", p.media_id, {"status": "READY", "sha256": p.sha256},
                     site_id=before["site_id"], event="media.ready")
    return Done(after)


async def _own(ctx: Ctx, media_id: UUID, lock: bool = False) -> Row:
    row = await ctx.tx.get("media_assets", media_id, lock=lock)
    if row is None or row["created_by"] != ctx.principal.user_id:
        raise not_found("File")
    return row


async def start_upload(app: Application, principal: Principal, envelope: CommandEnvelope) -> (
    Outcome):
    """Create the record and return a link the phone can upload to directly for 10 minutes."""
    done = await app.execute(envelope, principal)
    id = done.body["id"]
    try:
        url = await app.services.files.upload_url(f"{principal.org_id}/{id}", done.body["mime"],
                                                  done.body["size"])
    except Exception as exc:
        raise AppError(
            503,
            "STORAGE_NOT_CONFIGURED",
            "Evidence storage is not configured on the server yet.",
            "error.media.storage_unavailable",
        ) from exc
    return Outcome(done.status, {
        "media_id": id, "upload_url": url, "method": "PUT",
        "headers": {"Content-Type": done.body["mime"]},
        "expires_in": int(UPLOAD_TTL.total_seconds())}, done.replayed)


async def complete_upload(app: Application, principal: Principal, media_id: UUID,
                          key: str) -> Outcome:
    """Read the file back and trust only what is really in it, not what the phone claimed."""
    row = await app.query(principal, media_row, media_id=media_id)
    content = await app.services.files.read(f"{principal.org_id}/{media_id}")
    if content is None:
        raise conflict("UPLOAD_NOT_FOUND", "The file has not arrived yet. Please upload it again.")
    seen = await app.services.files.inspect(content)
    if len(content) > MAX_BYTES or SAME_MIME.get(seen.mime, seen.mime) != row["mime"]:
        await app.services.files.delete(f"{principal.org_id}/{media_id}")
        raise invalid("file", "is not the type or size that was announced")
    return await app.execute(CommandEnvelope(
        command="media.finish", org_id=principal.org_id, actor_id=principal.user_id,
        trigger_src="web_form", idempotency_key=key, occurred_at=app.clock(),
        payload={"media_id": str(media_id), "sha256": seen.sha256, "size": seen.size,
                 "phash": seen.phash}), principal)


@query(ALL)
async def media_row(ctx: Ctx, media_id: UUID) -> Row:
    return await _own(ctx, media_id)


@query(ALL)
async def viewable(ctx: Ctx, media_id: UUID) -> Row:
    """The uploader may view a file, and so may anyone who can see a record it is attached to."""
    row = await ctx.tx.get("media_assets", media_id)
    if row is None or row["status"] != "READY":
        raise not_found("File")
    links = await ctx.tx.find("evidence_links", {"media_id": media_id})
    allowed = row["created_by"] == ctx.principal.user_id or any(
        ctx.principal.can_access_site(x["site_id"])
        and (x["entity_type"] != "bill" or ctx.principal.can_view_financials) for x in links)
    if not allowed and not ctx.principal.org_wide:
        raise not_found("File")
    return {"id": row["id"], "mime": row["mime"]}


async def download_link(app: Application, principal: Principal, media_id: UUID) -> Row:
    row = await app.query(principal, viewable, media_id=media_id)
    url = await app.services.files.download_url(f"{principal.org_id}/{media_id}", row["mime"])
    return {"media_id": media_id, "url": url, "expires_in": 300}


@command("evidence.link", EvidenceCreate, ALL)
async def link_evidence(ctx: Ctx, p: EvidenceCreate) -> Done:
    media = await _own(ctx, p.media_id)
    if media["status"] != "READY":
        raise conflict("UPLOAD_NOT_READY", "The file has not finished uploading.")
    if p.entity_type == "bill" and not ctx.principal.can_view_financials:
        raise not_found("Bill")
    entity = await ctx.ref(LINKABLE[p.entity_type], p.entity_id)
    if p.entity_type == "transfer":
        site_id = next((s for s in (entity["to_site_id"], entity["from_site_id"])
                        if ctx.principal.can_access_site(s)), None)
        if site_id is None:
            raise not_found("Transfer")
    elif p.entity_type == "site":
        site_id = entity["id"]
    else:
        site_id = entity["site_id"]
    row = await ctx.tx.insert("evidence_links", media_id=p.media_id, entity_type=p.entity_type,
                              entity_id=p.entity_id, site_id=site_id,
                              created_by=ctx.principal.user_id)
    await ctx.record("evidence_link", row["id"], row, site_id=site_id)
    return Done(row, 201)


@query(ALL)
async def evidence(ctx: Ctx, page: PageParams, entity_type: str | None = None,
                   entity_id: UUID | None = None) -> Page:
    where = {**ctx.scope(), "entity_type": entity_type, "entity_id": entity_id}
    if not ctx.principal.can_view_financials:
        where["entity_type__ne"] = "bill"
    return await ctx.page("evidence_links", where, page)


async def earlier_uses(ctx: Ctx, media: Row) -> list[Row]:
    """Evidence links that already use this picture, including saved copies of it."""
    others = await ctx.tx.find("media_assets", {"status": "READY", "phash__isnull": False,
                                                "id__ne": media["id"]}, desc=True, limit=2000)
    value = int(media["phash"], 16)
    alike = [o["id"] for o in others if (int(o["phash"], 16) ^ value).bit_count() <= PHASH_LIMIT]
    return await ctx.tx.find("evidence_links", {"media_id__in": [*alike, media["id"]]})


async def check_reuse(ctx: Ctx, link: Row) -> bool:
    """Return True if this photo is new. If it matches an earlier one, ask for a review."""
    media = await ctx.tx.get("media_assets", link["media_id"])
    if media is None or not media["phash"]:
        return False
    earlier = [u for u in await earlier_uses(ctx, media) if u["entity_id"] != link["entity_id"]
               and u["created_at"] <= link["created_at"]]
    if not earlier:
        return True
    bill = link["entity_id"] if link["entity_type"] == "bill" else None
    await raise_signal(
        ctx, type="REPEATED_PHOTO", severity="REVIEW", site_id=link["site_id"],
        key=correlation_key(link["site_id"], bill_id=bill),
        dedupe_key=f"photo:{link['id']}", financial=bill is not None,
        message="This photo looks the same as one used earlier. Please take a new photo.",
        facts={"evidence_link_id": link["id"], "similar_to": [e["id"] for e in earlier]})
    return False
