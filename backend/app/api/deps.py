"""Shared request plumbing, and the two route builders used by every router.

A write route is a URL bound to a command. A read route is a URL bound to a query. Input models,
roles and rules live in the application layer, so a route cannot drift from them.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, get_type_hints
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.application.command_router import COMMANDS, Application, Outcome
from app.application.errors import AppError, unauthenticated
from app.application.principal import Principal
from app.application.schemas import CommandEnvelope, PageParams, Trigger, without

_bearer = HTTPBearer(auto_error=False, description="15-minute access token")
NO_STORE = {"Cache-Control": "no-store"}


def get_app(request: Request) -> Application:
    application: Application = request.app.state.application
    return application


App = Annotated[Application, Depends(get_app)]


async def get_principal(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> Principal:
    if credentials is None:
        raise unauthenticated()
    principal: Principal = await request.app.state.auth_service.authenticate(
        credentials.credentials)
    # Read by the request log. Identifiers only.
    request.state.org_id = str(principal.org_id)
    request.state.user_id = str(principal.user_id)
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def get_idempotency_key(
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> str:
    key = (idempotency_key or "").strip()
    if not 8 <= len(key) <= 200 or not key.isprintable():
        raise AppError(
            400, "IDEMPOTENCY_KEY_REQUIRED",
            "Send an Idempotency-Key header of 8 to 200 characters.",
            "error.idempotency.key_required")
    return key


IdempotencyKey = Annotated[str, Depends(get_idempotency_key)]


def page_params(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=300)] = None,
) -> PageParams:
    return PageParams(limit=limit, cursor=cursor)


Paging = Annotated[PageParams, Depends(page_params)]


def envelope_for(
    app: Application, principal: Principal, key: str, command: str, payload: dict[str, Any],
    src: Trigger = "web_form",
) -> CommandEnvelope:
    return CommandEnvelope(
        command=command, org_id=principal.org_id, actor_id=principal.user_id, trigger_src=src,
        idempotency_key=key, occurred_at=app.clock(), payload=payload)


def respond(outcome: Outcome) -> JSONResponse:
    headers = NO_STORE | ({"Idempotent-Replayed": "true"} if outcome.replayed else {})
    return JSONResponse(outcome.body, status_code=outcome.status, headers=headers)


def _path_names(path: str) -> list[str]:
    return re.findall(r"{(\w+)}", path)


def _name(method: str, path: str) -> str:
    return f"{method}_{re.sub(r'[^a-z0-9]+', '_', path).strip('_')}"


def _param(name: str, annotation: Any, default: Any = inspect.Parameter.empty) -> (
    inspect.Parameter):
    return inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, default=default,
                             annotation=annotation)


def write(router: APIRouter, method: str, path: str, command: str, status: int = 200) -> None:
    """Bind a URL to a command. ``{names}`` in the path fill the command's fields of that name."""
    spec, ids = COMMANDS[command], _path_names(path)
    model = without(spec.model, *ids) if ids else spec.model
    has_body = bool(model.model_fields)

    async def endpoint(**kw: Any) -> JSONResponse:
        app, principal, key = kw["app"], kw["principal"], kw["key"]
        payload = kw["body"].model_dump(mode="json", exclude_unset=True) if has_body else {}
        payload |= {name: str(kw[name]) for name in ids}
        return respond(await app.execute(envelope_for(app, principal, key, command, payload),
                                         principal))

    params = [_param("app", App), _param("principal", CurrentPrincipal),
              _param("key", IdempotencyKey), *(_param(n, UUID) for n in ids)]
    if has_body:
        params.append(_param("body", model))
    endpoint.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
    endpoint.__name__ = _name(method.lower(), path)
    endpoint.__doc__ = spec.handler.__doc__
    router.add_api_route(path, endpoint, methods=[method], status_code=status)


def read(router: APIRouter, path: str, fn: Callable[..., Awaitable[Any]], **fixed: Any) -> None:
    """Bind a URL to a query. The query's own parameters become path and query parameters."""
    hints = get_type_hints(fn, include_extras=True)
    wanted = [p for name, p in inspect.signature(fn).parameters.items()
              if name != "ctx" and name not in fixed]

    async def endpoint(**kw: Any) -> JSONResponse:
        app, principal = kw.pop("app"), kw.pop("principal")
        return JSONResponse(await app.query(principal, fn, **kw, **fixed), headers=NO_STORE)

    params = [_param("app", App), _param("principal", CurrentPrincipal)]
    for p in wanted:
        params.append(_param(p.name, Paging) if p.name == "page"
                      else _param(p.name, hints[p.name], p.default))
    endpoint.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
    endpoint.__name__ = _name("get", path)
    endpoint.__doc__ = fn.__doc__
    router.add_api_route(path, endpoint, methods=["GET"])
