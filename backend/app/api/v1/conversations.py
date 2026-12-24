"""Conversations, drafts, offline sync, media, ripple planning and imports."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import StringConstraints

from app.api.deps import (
    NO_STORE,
    App,
    CurrentPrincipal,
    IdempotencyKey,
    envelope_for,
    read,
    respond,
    write,
)
from app.application import conversations, importer, media, planning
from app.application.errors import forbidden
from app.application.principal import FINANCE
from app.application.schemas import Strict

router = APIRouter()

read(router, "/conversations", conversations.conversations)
write(router, "POST", "/conversations", "conversation.start", 201)
read(router, "/conversations/{conversation_id}/turns", conversations.turns)


@router.post("/conversations/{conversation_id}/turns", status_code=201)
async def take_turn(
    conversation_id: UUID, body: conversations.TurnRequest, app: App, principal: CurrentPrincipal,
    key: IdempotencyKey,
) -> JSONResponse:
    """Say or type something. The reply may carry a draft, which is saved only once confirmed."""
    return respond(await conversations.take_turn(app, principal, conversation_id, body, key))


read(router, "/pending-actions", conversations.pending_actions)
write(router, "POST", "/pending-actions", "pending_action.create", 201)
read(router, "/pending-actions/{pending_action_id}", conversations.pending_action)
write(router, "PATCH", "/pending-actions/{pending_action_id}", "pending_action.edit")
write(router, "POST", "/pending-actions/{pending_action_id}/cancel", "pending_action.cancel")


@router.post("/pending-actions/{pending_action_id}/confirm")
async def confirm(pending_action_id: UUID, app: App, principal: CurrentPrincipal,
                  key: IdempotencyKey) -> JSONResponse:
    return respond(await conversations.confirm(app, principal, pending_action_id, key))


@router.post("/sync/drafts")
async def sync_drafts(body: conversations.SyncRequest, app: App,
                      principal: CurrentPrincipal) -> JSONResponse:
    """Send entries made offline. Each ``client_draft_id`` is saved at most once."""
    return JSONResponse(await conversations.sync(app, principal, body), headers=NO_STORE)


# ---- media

@router.post("/media/uploads", status_code=201)
async def create_upload(body: media.UploadCreate, app: App, principal: CurrentPrincipal,
                        key: IdempotencyKey) -> JSONResponse:
    envelope = envelope_for(app, principal, key, "media.create",
                            body.model_dump(mode="json", exclude_unset=True))
    return respond(await media.start_upload(app, principal, envelope))


@router.post("/media/{media_id}/complete")
async def complete_upload(media_id: UUID, app: App, principal: CurrentPrincipal,
                          key: IdempotencyKey) -> JSONResponse:
    return respond(await media.complete_upload(app, principal, media_id, key))


@router.get("/media/{media_id}/url")
async def media_url(media_id: UUID, app: App, principal: CurrentPrincipal) -> JSONResponse:
    link = await media.download_link(app, principal, media_id)
    return JSONResponse({**link, "media_id": str(media_id)}, headers=NO_STORE)


read(router, "/evidence-links", media.evidence)
write(router, "POST", "/evidence-links", "evidence.link", 201)


# ---- ripple

class TwistRequest(Strict):
    text: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


@router.post("/ripple/parse-twist")
async def parse_twist(body: TwistRequest, app: App, principal: CurrentPrincipal) -> JSONResponse:
    """Turn a spoken what-if into mutations to check. Nothing is simulated or saved."""
    if principal.role not in FINANCE:
        raise forbidden()
    return JSONResponse(await conversations.parse_twist(app, principal, body.text),
                        headers=NO_STORE)


write(router, "POST", "/ripple/simulate", "ripple.simulate", 201)
read(router, "/ripple/{run_id}", planning.ripple_run)
write(router, "POST", "/ripple/{run_id}/apply", "ripple.apply")


# ---- imports

@router.get("/imports/template")
async def import_template(app: App, principal: CurrentPrincipal) -> Response:
    content = app.services.workbooks.template(importer.template_columns())
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="nirmaanops-import.xlsx"'})


@router.post("/imports", status_code=201)
async def upload_import(file: UploadFile, app: App, principal: CurrentPrincipal,
                        key: IdempotencyKey) -> JSONResponse:
    """Check a file and show what it would change. Nothing is loaded until it is committed."""
    content = await file.read(importer.MAX_BYTES + 1)
    return respond(await importer.upload(app, principal, file.filename or "", content, key))


read(router, "/imports/{import_id}", importer.import_job)
write(router, "POST", "/imports/{import_id}/commit", "import.commit")
