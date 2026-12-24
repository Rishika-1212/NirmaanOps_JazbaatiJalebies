"""The only way anything is written.

Forms, voice, WhatsApp, imports and offline sync all build a ``CommandEnvelope`` and call
``Application.execute``. One envelope is one transaction: business rows, audit rows, outbox rows
and the saved response commit together or roll back together.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from pydantic import BaseModel, ValidationError

from app.application import idempotency
from app.application.context import Ctx, Done
from app.application.errors import AppError, conflict, forbidden, invalid, not_found
from app.application.ports import Page, Services
from app.application.principal import Principal, present
from app.application.schemas import CommandEnvelope

Handler = Callable[[Ctx, Any], Awaitable[Done]]
MAX_CLOCK_SKEW = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class CommandSpec:
    name: str
    model: type[BaseModel]
    roles: frozenset[str]
    handler: Handler
    draftable: bool  # may come from voice, WhatsApp or offline sync
    finish: Callable[[Ctx, Any], Any] | None


COMMANDS: dict[str, CommandSpec] = {}


def command(
    name: str, model: type[BaseModel], roles: frozenset[str], *, draftable: bool = False,
    finish: Callable[[Ctx, Any], Any] | None = None,
) -> Callable[[Handler], Handler]:
    """Register a use case. ``finish`` adds one-time codes to the response after it is saved, so
    they are never stored."""

    def register(handler: Handler) -> Handler:
        if name in COMMANDS:
            raise RuntimeError(f"duplicate command {name}")
        COMMANDS[name] = CommandSpec(name, model, roles, handler, draftable, finish)
        return handler

    return register


def query[**P, R](roles: frozenset[str]) -> Callable[
    [Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]
]:
    """Mark a read use case with the roles that may call it."""

    def mark(fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        cast(Any, fn).roles = roles
        return fn

    return mark


@dataclass(frozen=True, slots=True)
class Outcome:
    status: int
    body: Any
    replayed: bool = False


def parse_payload(spec: CommandSpec, payload: dict[str, Any]) -> BaseModel:
    try:
        return spec.model.model_validate(payload)
    except ValidationError as exc:
        raise AppError(
            422, "VALIDATION_ERROR", "Some details need correction.", "error.common.validation",
            [{"field": ".".join(str(p) for p in e["loc"]), "issue": e["msg"]}
             for e in exc.errors()],
        ) from None


def _has_float(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_has_float(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_float(v) for v in value)
    return isinstance(value, float)


class Application:
    def __init__(
        self, services: Services, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self.services = services
        self.clock = clock

    async def execute(self, envelope: CommandEnvelope, principal: Principal) -> Outcome:
        if envelope.org_id != principal.org_id or envelope.actor_id != principal.user_id:
            raise ValueError("the envelope must be built from the authenticated principal")
        spec = COMMANDS.get(envelope.command)
        if spec is None:
            raise invalid("command", "unknown command")
        if principal.role not in spec.roles:
            raise forbidden()
        now = self.clock()
        if envelope.occurred_at > now + MAX_CLOCK_SKEW:
            raise invalid("occurred_at", "is in the future")
        payload = parse_payload(spec, envelope.payload)
        if _has_float(envelope.payload):  # inside free-form parts the model does not type
            raise invalid("payload", "send decimals as strings")

        async with self.services.db.tenant(principal.org_id) as tx:
            ctx = Ctx(
                tx, principal, self.services, now, envelope.occurred_at, envelope.command,
                envelope.trigger_src, envelope.pending_action_id,
            )
            saved = await idempotency.claim(tx, envelope, now)
            if saved is not None:
                done, replayed = Done(saved["response_json"], saved["response_status"]), True
            else:
                # Lock order everywhere: pending action, then documents, then stock balances.
                if envelope.pending_action_id is not None:
                    await self._take_pending(ctx, envelope)
                result = await spec.handler(ctx, payload)
                done, replayed = Done(present(result.body, principal), result.status,
                                      result.error), False
                if done.error is None:
                    await idempotency.save(tx, envelope, done.status, done.body, now)
        if done.error is not None:
            raise done.error
        body = spec.finish(ctx, done.body) if spec.finish else done.body
        return Outcome(done.status, present(body, principal), replayed)

    @staticmethod
    async def _take_pending(ctx: Ctx, envelope: CommandEnvelope) -> None:
        action = await ctx.tx.get("pending_actions", cast(Any, envelope.pending_action_id),
                                  lock=True)
        if action is None or action["created_by"] != ctx.principal.user_id:
            raise not_found("Pending action")
        if action["status"] != "PENDING":
            raise conflict("ACTION_ALREADY_HANDLED", "This entry was already handled.")
        if action["expires_at"] <= ctx.now:
            raise conflict("ACTION_EXPIRED", "This entry has expired. Please enter it again.")
        if action["command"] != envelope.command or action["payload"] != envelope.payload:
            raise conflict("ACTION_CHANGED", "This entry was changed. Please check it again.")
        await ctx.tx.update("pending_actions", action["id"], status="CONFIRMED", decided_at=ctx.now)

    async def query(
        self, principal: Principal, fn: Callable[..., Awaitable[Any]], **kw: Any
    ) -> Any:
        """Run a read use case in its own tenant transaction."""
        if principal.role not in cast(Any, fn).roles:
            raise forbidden()
        now = self.clock()
        async with self.services.db.tenant(principal.org_id) as tx:
            result = await fn(Ctx(tx, principal, self.services, now, now), **kw)
        if isinstance(result, Page):
            result = {"items": result.items, "next_cursor": result.next_cursor}
        return present(result, principal)
