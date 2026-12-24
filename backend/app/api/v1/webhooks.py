"""WhatsApp webhook."""

import json
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Header, Query, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import StringConstraints

from app.api.deps import App
from app.application.errors import AppError, invalid, not_found
from app.application.ports import WhatsAppGateway
from app.application.schemas import Phone, Strict
from app.application.whatsapp import handle_message

router = APIRouter(tags=["webhooks"])
MAX_BODY = 1024 * 1024


def _gateway(request: Request) -> WhatsAppGateway:
    gateway: WhatsAppGateway = request.app.state.whatsapp_gateway
    return gateway


@router.get("/webhooks/whatsapp")
async def verify(
    request: Request,
    mode: Annotated[str, Query(alias="hub.mode")] = "",
    token: Annotated[str, Query(alias="hub.verify_token")] = "",
    challenge: Annotated[str, Query(alias="hub.challenge", max_length=200)] = "",
) -> PlainTextResponse:
    if mode != "subscribe" or not _gateway(request).verify_token_ok(token):
        raise AppError(403, "FORBIDDEN", "Verification failed.", "error.auth.forbidden")
    return PlainTextResponse(challenge)


@router.post("/webhooks/whatsapp")
async def receive(
    request: Request, app: App, background: BackgroundTasks,
    signature: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
) -> Response:
    """Answer Meta at once and do the work afterwards; slow answers make Meta send again."""
    raw = await request.body()
    if len(raw) > MAX_BODY or not _gateway(request).signature_ok(raw, signature):
        raise AppError(401, "BAD_SIGNATURE", "The signature is not valid.",
                       "error.webhook.bad_signature")
    try:
        body = json.loads(raw)
    except ValueError:
        raise invalid("body", "is not JSON") from None
    for message in _gateway(request).parse(body):
        background.add_task(handle_message, app, message.phone, message.message_id, message.text)
    return Response(status_code=200, background=background)


class SimulatedMessage(Strict):
    phone: Phone
    text: Annotated[str, StringConstraints(min_length=1, max_length=4000)]


@router.post("/webhooks/whatsapp/simulate", status_code=202, include_in_schema=False)
async def simulate(body: SimulatedMessage, request: Request, app: App) -> dict[str, str]:
    """Development only: act as if this phone had sent a message. Does not exist in production."""
    if not _gateway(request).simulator_enabled:
        raise not_found()
    message_id = f"sim.{uuid4()}"
    await handle_message(app, body.phone, message_id, body.text)
    return {"message_id": message_id}
