"""WhatsApp messages in and out. Inbound messages become ordinary conversation turns."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from pydantic import StringConstraints

from app.application.command_router import Application, command, query
from app.application.context import Ctx, Done
from app.application.conversations import (
    TurnRequest,
    confirm,
    domain_error_body,
    pending_actions,
    take_turn,
)
from app.application.errors import AppError
from app.application.ports import Row
from app.application.principal import ALL, Principal
from app.application.schemas import CommandEnvelope, PageParams, Strict
from app.domain.common import DomainError

YES = {"yes", "y", "ok", "ha", "haan", "han", "ho", "hoy", "confirm", "1", "हाँ", "हां", "हो", "होय"}
NO = {"no", "n", "nahi", "nahin", "nako", "cancel", "2", "नहीं", "नाही", "नको"}


class InboundSave(Strict):
    wa_message_id: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    body: Annotated[str, StringConstraints(max_length=4000)]


class OutboundSave(Strict):
    user_id: UUID
    body: Annotated[str, StringConstraints(min_length=1, max_length=4000)]


@command("whatsapp.receive", InboundSave, ALL)
async def receive(ctx: Ctx, p: InboundSave) -> Done:
    row = await ctx.tx.insert("whatsapp_inbound", wa_message_id=p.wa_message_id, body=p.body,
                              user_id=ctx.principal.user_id)
    await ctx.record("whatsapp_message", row["id"], {"status": "RECEIVED"})
    return Done({"id": row["id"]}, 201)


@command("whatsapp.queue", OutboundSave, ALL)
async def queue_message(ctx: Ctx, p: OutboundSave) -> Done:
    row = await ctx.tx.insert("whatsapp_outbound", user_id=p.user_id, body=p.body)
    await ctx.record("whatsapp_message", row["id"], {"status": "QUEUED"}, event="whatsapp.queue")
    return Done({"id": row["id"]}, 201)


@query(ALL)
async def latest_conversation(ctx: Ctx) -> Row:
    found = await ctx.tx.find("conversations", {
        "created_by": ctx.principal.user_id, "channel": "whatsapp"}, desc=True, limit=1)
    return {"id": found[0]["id"] if found else None}


async def sender_principal(app: Application, phone: str) -> Principal | None:
    """An active user with this number, or ``None``. Strangers get no reply at all."""
    found = await app.services.db.find_user_by_phone(phone)
    if found is None:
        return None
    user_id, org_id = found
    async with app.services.db.tenant(org_id) as tx:
        user = await tx.get("users", user_id)
    if user is None or user["status"] != "ACTIVE":
        return None
    return Principal(user_id, org_id, user["full_name"], user["role"],
                     tuple(user["site_scope_ids"]))


async def handle_message(app: Application, phone: str, message_id: str, text: str) -> None:
    """Process one inbound message exactly once."""
    principal = await sender_principal(app, phone)
    if principal is None:
        return

    async def run(name: str, payload: dict[str, Any], step: str) -> Any:
        return await app.execute(CommandEnvelope(
            command=name, org_id=principal.org_id, actor_id=principal.user_id,
            trigger_src="whatsapp", idempotency_key=f"wa:{message_id}:{step}",
            occurred_at=app.clock(), payload=payload), principal)

    try:
        saved = await run("whatsapp.receive", {"wa_message_id": message_id, "body": text}, "in")
    except AppError as exc:
        if exc.code in ("ALREADY_EXISTS", "REQUEST_IN_PROGRESS"):
            return
        raise
    if saved.replayed:
        return  # Meta delivers the same message more than once
    reply = await _answer(app, principal, message_id, text.strip(), run)
    await run("whatsapp.queue", {"user_id": str(principal.user_id), "body": reply}, "out")


async def _answer(app: Application, principal: Principal, message_id: str, text: str,
                  run: Any) -> str:
    word = text.casefold().strip(" .!")
    if word in YES | NO:
        waiting = (await app.query(principal, pending_actions, page=PageParams(limit=1)))["items"]
        if not waiting:
            return "There is nothing waiting for your confirmation."
        id = UUID(waiting[0]["id"])
        try:
            if word in NO:
                await run("pending_action.cancel", {"pending_action_id": str(id)}, "cancel")
                return "Cancelled. Nothing was saved."
            await confirm(app, principal, id, f"wa:{message_id}:confirm", "whatsapp")
            return "Saved."
        except AppError as exc:
            return exc.message
        except DomainError as exc:
            return str(domain_error_body(exc)["message"])
    conversation = (await app.query(principal, latest_conversation))["id"]
    if conversation is None:
        started = await run("conversation.start", {"channel": "whatsapp"}, "start")
        conversation = started.body["id"]
    turn = await take_turn(app, principal, UUID(str(conversation)),
                           TurnRequest(text=text or "?"), f"wa:{message_id}:turn")
    reply: str = turn.body["turn"]["text"]
    if turn.body["pending_action"]:
        reply += "\n\nReply YES to save or NO to cancel."
    return reply


async def send_queued(app: Application, org_id: UUID, message_id: UUID) -> str:
    """Send one queued message. The row is claimed first, so a retried job cannot send it twice."""
    async with app.services.db.tenant(org_id) as tx:
        row = await tx.get("whatsapp_outbound", message_id, lock=True)
        if row is None or row["status"] != "QUEUED":
            return "SKIPPED"
        user = await tx.get("users", row["user_id"])
        await tx.update("whatsapp_outbound", message_id, status="SENDING")
    assert user is not None
    provider_id = await app.services.whatsapp.send_text(user["phone"], row["body"])
    status = "SENT" if provider_id else "NOT_CONFIGURED"
    async with app.services.db.tenant(org_id) as tx:
        await tx.update("whatsapp_outbound", message_id, status=status, provider_id=provider_id)
    return status


@query(ALL)
async def outbound_messages(ctx: Ctx) -> dict[str, Any]:
    rows = await ctx.tx.find("whatsapp_outbound", {}, desc=True, limit=50)
    return {"items": rows}
