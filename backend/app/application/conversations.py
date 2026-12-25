"""Conversations, drafts waiting for a yes, and offline sync.

A model or a phone can only ever propose. A person confirms, and the confirmed draft then goes
through the same command path as a form.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field, StringConstraints

from app.application.command_router import (
    COMMANDS,
    Application,
    Outcome,
    command,
    parse_payload,
    query,
)
from app.application.context import DEFAULT_PREFERENCES, Ctx, Done
from app.application.errors import AppError, conflict, invalid, not_found
from app.application.ports import Page, Row, TurnInput, TurnResult
from app.application.principal import ALL, Principal, present
from app.application.schemas import CommandEnvelope, PageParams, Strict, Trigger
from app.domain.common import DomainError
from app.domain.risk import guard_wording

DRAFT_TTL = timedelta(minutes=30)
Channel = Literal["voice", "whatsapp", "web_form"]


class ConversationStart(Strict):
    channel: Channel = "voice"
    site_id: UUID | None = None


class TurnSave(Strict):
    conversation_id: UUID
    text: Annotated[str, StringConstraints(max_length=4000)]
    media_id: UUID | None = None
    reply: Annotated[str, StringConstraints(max_length=4000)]
    draft_command: str | None = None
    draft_payload: dict[str, Any] = {}
    ai_mode: Literal["live", "replay"] | None = None  # how a recording was understood


class DraftSave(Strict):
    draft_command: str
    draft_payload: dict[str, Any]
    channel: Channel
    summary: Annotated[str, StringConstraints(max_length=500)] | None = None


class DraftEdit(Strict):
    pending_action_id: UUID
    payload: dict[str, Any]


class DraftRef(Strict):
    pending_action_id: UUID


class TurnRequest(Strict):
    text: Annotated[str, StringConstraints(min_length=1, max_length=4000)] | None = None
    media_id: UUID | None = None
    # Browser recordings carry no length of their own, so the client states it.
    duration_ms: Annotated[int, Field(ge=1, le=600_000)] | None = None


class SyncItem(Strict):
    client_draft_id: Annotated[str, StringConstraints(min_length=8, max_length=100)]
    command: str
    schema_version: Literal[1] = 1
    occurred_at: AwareDatetime
    payload: dict[str, Any]


class SyncRequest(Strict):
    drafts: Annotated[list[SyncItem], Field(min_length=1, max_length=100)]


def check_draft(name: str, payload: dict[str, Any], principal: Principal) -> None:
    """A proposed command must be one this person may give this way, with a valid payload."""
    spec = COMMANDS.get(name)
    if spec is None or not spec.draftable:
        raise invalid("command", "cannot be entered this way")
    if principal.role not in spec.roles:
        raise AppError(403, "FORBIDDEN", "Your role does not allow this action.",
                       "error.auth.forbidden")
    parse_payload(spec, payload)


async def _save_draft(ctx: Ctx, name: str, payload: dict[str, Any], channel: str,
                      summary: str | None, conversation_id: UUID | None = None) -> Row:
    check_draft(name, payload, ctx.principal)
    draft = await ctx.tx.insert(
        "pending_actions", command=name, payload=payload, channel=channel, summary=summary,
        conversation_id=conversation_id, created_by=ctx.principal.user_id,
        expires_at=ctx.now + DRAFT_TTL)
    await ctx.record("pending_action", draft["id"], {"command": name, "status": "PENDING"})
    return draft


@command("conversation.start", ConversationStart, ALL)
async def start(ctx: Ctx, p: ConversationStart) -> Done:
    if p.site_id:
        await ctx.ref("sites", p.site_id)
    row = await ctx.tx.insert("conversations", channel=p.channel, site_id=p.site_id,
                              created_by=ctx.principal.user_id, last_turn_at=ctx.now)
    await ctx.record("conversation", row["id"], row, site_id=p.site_id)
    return Done(row, 201)


async def _own_conversation(ctx: Ctx, id: UUID, lock: bool = False) -> Row:
    row = await ctx.tx.get("conversations", id, lock=lock)
    if row is None or row["created_by"] != ctx.principal.user_id:
        raise not_found("Conversation")
    return row


@command("conversation.save_turn", TurnSave, ALL)
async def save_turn(ctx: Ctx, p: TurnSave) -> Done:
    conversation = await _own_conversation(ctx, p.conversation_id, lock=True)
    draft = None
    if p.draft_command:
        draft = await _save_draft(ctx, p.draft_command, p.draft_payload, conversation["channel"],
                                  p.reply[:500], p.conversation_id)
    said = await ctx.tx.insert("conversation_turns", conversation_id=p.conversation_id,
                               role="user", text=p.text, media_id=p.media_id)
    reply = await ctx.tx.insert(
        "conversation_turns", id=uuid4(), conversation_id=p.conversation_id, role="assistant",
        text=p.reply, pending_action_id=draft["id"] if draft else None)
    await ctx.tx.update("conversations", p.conversation_id, last_turn_at=ctx.now,
                        title=conversation["title"] or p.text[:80])
    # The audit row notes that a turn happened. What was said stays only in the turn itself.
    await ctx.record("conversation", p.conversation_id,
                     {"has_draft": draft is not None, "ai_mode": p.ai_mode})
    return Done({"turn": reply, "user_turn": said, "pending_action": draft,
                 "ai_mode": p.ai_mode}, 201)


@command("pending_action.create", DraftSave, ALL)
async def create_draft(ctx: Ctx, p: DraftSave) -> Done:
    return Done(await _save_draft(ctx, p.draft_command, p.draft_payload, p.channel, p.summary), 201)


async def _own_draft(ctx: Ctx, id: UUID) -> Row:
    row = await ctx.tx.get("pending_actions", id, lock=True)
    if row is None or row["created_by"] != ctx.principal.user_id:
        raise not_found("Pending action")
    if row["status"] != "PENDING":
        raise conflict("ACTION_ALREADY_HANDLED", "This entry was already handled.")
    return row


@command("pending_action.edit", DraftEdit, ALL)
async def edit_draft(ctx: Ctx, p: DraftEdit) -> Done:
    before = await _own_draft(ctx, p.pending_action_id)
    parse_payload(COMMANDS[before["command"]], p.payload)
    after = await ctx.tx.update("pending_actions", before["id"], payload=p.payload)
    await ctx.record("pending_action", before["id"], after, before=before)
    return Done(after)


@command("pending_action.cancel", DraftRef, ALL)
async def cancel_draft(ctx: Ctx, p: DraftRef) -> Done:
    before = await _own_draft(ctx, p.pending_action_id)
    after = await ctx.tx.update("pending_actions", before["id"], status="CANCELLED",
                                decided_at=ctx.now)
    await ctx.record("pending_action", before["id"], after, before=before)
    return Done(after)


# ---- reads

@query(ALL)
async def conversations(ctx: Ctx, page: PageParams) -> Page:
    return await ctx.page("conversations", {"created_by": ctx.principal.user_id}, page)


@query(ALL)
async def turns(ctx: Ctx, conversation_id: UUID, page: PageParams) -> Page:
    await _own_conversation(ctx, conversation_id)
    return await ctx.page("conversation_turns", {"conversation_id": conversation_id}, page)


@query(ALL)
async def pending_actions(ctx: Ctx, page: PageParams, status: str | None = "PENDING") -> Page:
    return await ctx.page("pending_actions",
                          {"created_by": ctx.principal.user_id, "status": status}, page)


@query(ALL)
async def pending_action(ctx: Ctx, pending_action_id: UUID) -> Row:
    row = await ctx.tx.get("pending_actions", pending_action_id)
    if row is None or row["created_by"] != ctx.principal.user_id:
        raise not_found("Pending action")
    return row


@query(ALL)
async def turn_input(ctx: Ctx, text: str, conversation_id: UUID | None = None) -> TurnInput:
    """Names the model may refer to, limited to what this person can see. No rates or wages."""
    language = DEFAULT_PREFERENCES["language"]
    if ctx.principal.user_id:
        user = await ctx.tx.get("users", ctx.principal.user_id)
        language = (user or {}).get("preferences", {}).get("language", language)

    def pick(rows: list[Row], *keys: str) -> list[Row]:
        return [{k: str(r[k]) if isinstance(r[k], UUID) else r[k] for k in keys} for r in rows]

    history = await ctx.tx.find("conversation_turns", {"conversation_id": conversation_id},
                                desc=True, limit=10) if conversation_id else []
    return TurnInput(
        text=text, language=language, role=ctx.principal.role, now=ctx.now,
        sites=pick(await ctx.tx.find("sites", ctx.scope(column="id")), "id", "name"),
        materials=pick(await ctx.tx.find("materials"), "id", "name", "unit", "category"),
        tasks=pick(await ctx.tx.find("tasks", {
            **ctx.scope(), "status__in": ["PLANNED", "ACTIVE", "ON_HOLD"]}),
            "id", "name", "site_id"),
        workers=pick(await ctx.tx.find("workers", {**ctx.scope(), "status": "ACTIVE"}),
                     "id", "name", "skills", "site_id"),
        vendors=pick(await ctx.tx.find("vendors"), "id", "name"),
        history=pick(list(reversed(history)), "role", "text"),
    )


# ---- flows that call a model. The model runs outside any database transaction.

def _envelope(app: Application, principal: Principal, name: str, payload: dict[str, Any],
              key: str, src: Trigger, occurred_at: datetime | None = None,
              pending_action_id: UUID | None = None) -> CommandEnvelope:
    return CommandEnvelope(
        command=name, org_id=principal.org_id, actor_id=principal.user_id, trigger_src=src,
        idempotency_key=key, occurred_at=occurred_at or app.clock(), payload=payload,
        pending_action_id=pending_action_id)


async def take_turn(app: Application, principal: Principal, conversation_id: UUID,
                    request: TurnRequest, key: str) -> Outcome:
    """Understand one message and reply, with a draft to confirm when there is one."""
    if (request.text is None) == (request.media_id is None):
        raise invalid("text", "send either text or a voice recording")
    page = PageParams(limit=1)
    await app.query(principal, turns, conversation_id=conversation_id, page=page)
    if saved := await _saved_turn(app, principal, conversation_id, request, key):
        return saved
    text = request.text
    if text is None:
        assert request.media_id is not None
        text = await _transcribe(app, principal, request.media_id, request.duration_ms)
    context = await _context(app, principal, text, conversation_id)
    result = await app.services.ai.understand(context)
    payload: dict[str, Any] = {
        "conversation_id": str(conversation_id), "text": text, "reply": result.reply_text,
        "media_id": str(request.media_id) if request.media_id else None,
        "ai_mode": app.services.ai.mode if request.media_id else None}
    if result.command and not result.needs_clarification:
        problem = _problem(result, principal)
        if problem:
            payload["reply"] = problem
        else:
            payload |= {"draft_command": result.command, "draft_payload": result.payload}
    payload["reply"] = guard_wording(payload["reply"])
    try:
        return await app.execute(
            _envelope(app, principal, "conversation.save_turn", payload, key, "voice"), principal)
    except AppError as exc:
        # The same request may have finished first with a slightly different transcript.
        if exc.code == "IDEMPOTENCY_CONFLICT" and (
                saved := await _saved_turn(app, principal, conversation_id, request, key)):
            return saved
        raise


async def _saved_turn(app: Application, principal: Principal, conversation_id: UUID,
                      request: TurnRequest, key: str) -> Outcome | None:
    """The answer already given to this request, so a retry never asks the model again.

    A model may word the same recording differently the second time, so the usual comparison of
    the whole payload would refuse an honest retry. What the person sent is compared instead.
    """
    async with app.services.db.tenant(principal.org_id) as tx:
        rows = await tx.find("idempotency_keys", {"key": key})
    if not rows or rows[0]["expires_at"] <= app.clock():
        return None
    body = rows[0]["response_json"]
    said = body.get("user_turn") if isinstance(body, dict) else None
    if said is None:
        return None  # another command's key; ``execute`` refuses it
    media_id = str(request.media_id) if request.media_id else None
    if (said["conversation_id"] != str(conversation_id) or said["media_id"] != media_id
            or (media_id is None and said["text"] != request.text)):
        raise conflict("IDEMPOTENCY_CONFLICT",
                       "This Idempotency-Key was already used for a different request.")
    return Outcome(rows[0]["response_status"], present(body, principal), True)


def _problem(result: TurnResult, principal: Principal) -> str | None:
    """Turn an invalid proposal into a question instead of an error."""
    try:
        check_draft(result.command or "", result.payload, principal)
    except AppError as exc:
        if exc.details:
            missing = ", ".join(d["field"].replace("_", " ") for d in exc.details)
            return f"Please check these details and say it again: {missing}."
        return exc.message
    return None


async def _context(app: Application, principal: Principal, text: str,
                   conversation_id: UUID | None = None) -> TurnInput:
    async with app.services.db.tenant(principal.org_id) as tx:
        now = app.clock()
        return await turn_input(Ctx(tx, principal, app.services, now, now), text=text,
                                conversation_id=conversation_id)


async def _transcribe(app: Application, principal: Principal, media_id: UUID,
                      duration_ms: int | None = None) -> str:
    async with app.services.db.tenant(principal.org_id) as tx:
        media = await tx.get("media_assets", media_id)
    if media is None or media["created_by"] != principal.user_id:
        raise not_found("Recording")
    if media["status"] != "READY" or not media["mime"].startswith("audio/"):
        raise invalid("media_id", "is not a finished voice recording")
    content = await app.services.files.read(media["storage_key"])
    if content is None:
        raise not_found("Recording")
    language = (await app.query(principal, _language))["language"]
    return await app.services.ai.transcribe(
        content, media["mime"], language, duration_ms / 1000 if duration_ms else None)


@query(ALL)
async def _language(ctx: Ctx) -> Row:
    user = await ctx.tx.get("users", ctx.principal.user_id) if ctx.principal.user_id else None
    return {"language": (user or {}).get("preferences", {}).get("language", "en")}


async def parse_twist(app: Application, principal: Principal, text: str) -> Row:
    """Turn a spoken what-if into mutations to look at. Nothing is simulated or saved."""
    result = await app.services.ai.parse_twist(await _context(app, principal, text))
    return {"mutations": result.mutations, "needs_clarification": result.needs_clarification,
            "question": result.question}


async def confirm(app: Application, principal: Principal, pending_action_id: UUID,
                  key: str, src: Trigger | None = None) -> Outcome:
    draft = await app.query(principal, pending_action, pending_action_id=pending_action_id)
    async with app.services.db.tenant(principal.org_id) as tx:
        raw = await tx.get("pending_actions", pending_action_id)  # unredacted payload
    assert raw is not None
    trigger = src or {"voice": "voice", "whatsapp": "whatsapp"}.get(draft["channel"], "web_form")
    return await app.execute(_envelope(
        app, principal, raw["command"], raw["payload"], key, trigger,  # type: ignore[arg-type]
        pending_action_id=pending_action_id), principal)


async def sync(app: Application, principal: Principal, request: SyncRequest) -> Row:
    """Replay entries saved on a phone while offline, oldest first.

    Each is its own transaction with its own result, so one bad entry does not block the rest.
    The draft id is the idempotency key, so sending the same batch twice is safe.
    """
    results = []
    for item in sorted(request.drafts, key=lambda d: d.occurred_at):
        entry: Row = {"client_draft_id": item.client_draft_id}
        try:
            check_draft(item.command, item.payload, principal)
            done = await app.execute(_envelope(
                app, principal, item.command, item.payload, f"sync:{item.client_draft_id}",
                "offline_sync", item.occurred_at), principal)
            entry |= {"status": "REPLAYED" if done.replayed else "SAVED", "result": done.body}
        except AppError as exc:
            retry = exc.code == "REQUEST_IN_PROGRESS"
            entry |= {"status": "RETRY" if retry else "REJECTED", "error": {
                "code": exc.code, "message": exc.message, "speak_key": exc.speak_key,
                "details": exc.details}}
        except DomainError as exc:
            entry |= {"status": "REJECTED", "error": domain_error_body(exc)}
        results.append(entry)
    return {"results": results}


def domain_error_body(exc: DomainError) -> Row:
    return {"code": exc.code, "message": exc.message,
            "speak_key": f"error.domain.{exc.code.lower()}",
            "details": [{"field": k, "issue": str(v)} for k, v in exc.facts.items()]}
