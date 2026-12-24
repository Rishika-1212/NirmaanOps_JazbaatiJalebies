"""Composition root: settings, logging, middleware, health checks, realtime, router mounting.

Run with ``uvicorn app.main:create_app --factory --no-access-log``.

This is the only module that sees both the API and infrastructure layers. Any module placed in
``app/api/v1`` that exposes a ``router`` is mounted under ``/api/v1`` automatically.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import importlib
import json
import logging
import pkgutil
import time
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import sqlalchemy as sa
from fastapi import APIRouter, FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import app.api.v1 as api_v1
from app.api.v1.auth import AuthHttpConfig
from app.application.conversations import domain_error_body
from app.application.errors import AppError, not_found
from app.application.principal import Principal
from app.config import Settings
from app.container import build_application
from app.domain.common import DomainError
from app.infrastructure.auth.security import PostgresAuthService
from app.infrastructure.storage.files import LocalStorage
from app.infrastructure.whatsapp.cloud import CloudGateway
from app.logs import configure_logging, describe_exception, request_id_var

log = logging.getLogger("nirmaanops")


# --------------------------------------------------------------------------- error envelope

def error_response(
    status: int, code: str, message: str, speak_key: str,
    details: list[dict[str, str]] | None = None, headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        {
            "error": {
                "code": code,
                "message": message,
                "speak_key": speak_key,
                "details": details or [],
                "request_id": request_id_var.get(),
            }
        },
        status_code=status,
        headers=dict(headers or {}),
    )


def internal_error() -> JSONResponse:
    return error_response(
        500, "INTERNAL_ERROR", "Something went wrong. Please try again.", "error.common.internal"
    )


async def handle_expected(_: Request, exc: Exception) -> JSONResponse:
    err = cast(AppError, exc)
    return error_response(err.status, err.code, err.message, err.speak_key, err.details)


async def handle_domain(_: Request, exc: Exception) -> JSONResponse:
    """A broken business rule, such as not enough stock, or a question that must be answered."""
    return error_response(422, **domain_error_body(cast(DomainError, exc)))


async def handle_validation(_: Request, exc: Exception) -> JSONResponse:
    # Pydantic's ``input`` and ``ctx`` are left out: they would echo a PIN or phone number.
    details = [
        {"field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]), "issue": e["msg"]}
        for e in cast(RequestValidationError, exc).errors()
    ]
    return error_response(
        422, "VALIDATION_ERROR", "Some details need correction.", "error.common.validation",
        details,
    )


async def handle_http(_: Request, exc: Exception) -> JSONResponse:
    err = cast(HTTPException, exc)
    known = {
        404: ("NOT_FOUND", "Not found.", "error.common.not_found"),
        405: ("METHOD_NOT_ALLOWED", "This action is not supported here.",
              "error.common.method_not_allowed"),
    }
    code, message, speak_key = known.get(
        err.status_code,
        ("REQUEST_REJECTED", "The request could not be accepted.", "error.common.rejected"),
    )
    return error_response(
        err.status_code, code, message, speak_key, headers=getattr(err, "headers", None)
    )


# --------------------------------------------------------------------------- middleware

class RequestContextMiddleware:
    """Assign ``X-Request-ID``, write one log line per request, turn crashes into the envelope."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Only UUIDs are accepted from clients, so nobody can put personal data in our logs.
        try:
            request_id = str(UUID(Headers(scope=scope).get("x-request-id", "")))
        except ValueError:
            request_id = str(uuid4())
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = 0

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_with_id)
            except Exception:
                log.exception("unhandled error")
                if status:
                    raise  # headers are already sent; the server must drop the connection
                await internal_error()(scope, receive, send_with_id)
        finally:
            path = scope["path"]
            if path not in ("/healthz", "/readyz"):
                route = scope.get("route")
                state = scope.get("state", {})
                log.info("request", extra={
                    "method": scope["method"],
                    # The template, never the raw path or query string.
                    "route": getattr(route, "path", "unmatched"),
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "org_id": state.get("org_id"),
                    "user_id": state.get("user_id"),
                })
            request_id_var.reset(token)


class RateLimitMiddleware:
    """Fixed one-minute windows per client IP, shared across processes through Redis.

    Fails open if Redis is down. Guessing is still stopped by the per-account lock in PostgreSQL.
    """

    SENSITIVE = frozenset({
        "/api/v1/auth/login", "/api/v1/auth/enrol",
        "/api/v1/auth/google/start", "/api/v1/auth/google/callback",
    })
    INCR = (
        "local n = redis.call('INCR', KEYS[1]) "
        "if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end return n"
    )

    def __init__(self, app: ASGIApp, *, redis: Redis, default: int, sensitive: int) -> None:
        self.app = app
        self.redis = redis
        self.default = default
        self.sensitive = sensitive

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in ("/healthz", "/readyz"):
            await self.app(scope, receive, send)
            return
        is_sensitive = scope["path"].rstrip("/") in self.SENSITIVE
        bucket, limit = (
            ("auth", self.sensitive) if is_sensitive else ("api", self.default)
        )
        client = scope.get("client")
        ip = hashlib.sha256((client[0] if client else "unknown").encode()).hexdigest()[:24]
        now = int(time.time())
        try:
            count = int(await cast(Any, self.redis.eval(
                self.INCR, 1, f"rl:{bucket}:{ip}:{now // 60}", "60"
            )))
        except (RedisError, OSError):
            log.warning("rate limiter unavailable", extra={"check": "redis"})
            count = 0
        if count > limit:
            response = error_response(
                429, "RATE_LIMITED", "Too many requests. Please wait a minute.",
                "error.common.rate_limited", headers={"Retry-After": str(60 - now % 60)},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


# --------------------------------------------------------------------------- health

health = APIRouter(tags=["health"])


async def check_database(engine: AsyncEngine) -> bool:
    try:
        async with asyncio.timeout(3), engine.connect() as conn:
            await conn.execute(sa.text("SELECT 1"))
        return True
    except (SQLAlchemyError, OSError, TimeoutError):
        return False


async def check_redis(redis: Redis) -> bool:
    try:
        async with asyncio.timeout(3):
            await cast(Any, redis.ping())
        return True
    except (RedisError, OSError, TimeoutError):
        return False


@health.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness: the process answers. Checks no dependency, so an outage elsewhere does not
    make the platform restart healthy containers."""
    return {"status": "ok"}


@health.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    """Readiness: this instance can serve traffic."""
    state = request.app.state
    database, redis = await asyncio.gather(
        check_database(state.engine), check_redis(state.redis)
    )
    ready = database and redis
    return JSONResponse(
        {
            "status": "ready" if ready else "not_ready",
            "checks": {
                "database": "ok" if database else "down",
                "redis": "ok" if redis else "down",
            },
        },
        status_code=200 if ready else 503,
    )


# --------------------------------------------------------------------------- local file links

local_files = APIRouter(include_in_schema=False)


def _local_link(request: Request, token: str, action: str) -> tuple[LocalStorage, dict[str, Any]]:
    storage = request.app.state.application.services.files
    claims = storage.open_link(token, action)
    if claims is None:
        raise not_found("File")
    return storage, claims


@local_files.put("/media/local/{token}", status_code=204)
async def local_upload(token: str, request: Request) -> Response:
    """Stands in for R2's signed upload link during development."""
    storage, claims = _local_link(request, token, "put")
    content = bytearray()
    async for chunk in request.stream():
        content += chunk
        if len(content) > claims["size"]:
            break
    if len(content) != claims["size"] or request.headers.get("content-type") != claims["mime"]:
        raise AppError(400, "UPLOAD_MISMATCH", "The file is not the one that was announced.",
                       "error.media.mismatch")
    await storage.write(claims["key"], bytes(content))
    return Response(status_code=204)


@local_files.get("/media/local/{token}")
async def local_download(token: str, request: Request) -> Response:
    storage, claims = _local_link(request, token, "get")
    content = await storage.read(claims["key"])
    if content is None:
        raise not_found("File")
    return Response(content, media_type=claims["mime"], headers={
        "Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'"})


# --------------------------------------------------------------------------- realtime

WS_AUTH_TIMEOUT_S = 10
WS_PING_S = 20
WS_UNAUTHENTICATED = 4401
WS_UNTRUSTED_ORIGIN = 4403

# Even a bare id tells field users that a bill or cash record exists, so these are withheld.
FINANCIAL_RESOURCES = frozenset({
    "bill", "payment_obligation", "funding_tranche", "payroll_run", "worker_advance",
    "tally_export", "org_tally_map", "org_assumptions", "contract_rate", "risk_signal",
    "risk_case", "ripple_run",
})

PERSONAL_RESOURCES = frozenset({"conversation", "pending_action", "whatsapp_message"})

realtime = APIRouter()


def realtime_channel(org_id: UUID | str) -> str:
    """Redis channel for one tenant. The outbox relay publishes here as JSON:
    ``{"event_type", "resource_type", "resource_id", "site_id"}``."""
    return f"rt:{org_id}"


def visible_event(raw: bytes | str, principal: Principal) -> dict[str, str | None] | None:
    """Return the ids to forward, or ``None`` if this user may not see the event.

    The message is rebuilt from named fields, so extra data in the payload cannot leak.
    """
    try:
        data = json.loads(raw)
        site_id = UUID(data["site_id"]) if data.get("site_id") else None
        event: dict[str, str | None] = {
            "type": "event",
            "event_type": str(data["event_type"]),
            "resource_type": str(data["resource_type"]),
            "resource_id": str(UUID(data["resource_id"])),
            "site_id": str(site_id) if site_id else None,
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        log.warning("dropped malformed realtime event")
        return None
    if event["resource_type"] == "user_preferences":
        return event if event["resource_id"] == str(principal.user_id) else None
    if event["resource_type"] in PERSONAL_RESOURCES:
        return None  # concerns one person, and the event does not say whom
    if not principal.can_access_site(site_id):
        return None
    if event["resource_type"] in FINANCIAL_RESOURCES and not principal.can_view_financials:
        return None
    return event


@realtime.websocket("/ws")
async def websocket(ws: WebSocket) -> None:
    """Tell clients which records changed. They refetch through the API, which applies RBAC.

    The first message must be ``{"type": "auth", "access_token": "..."}``. The token is not
    accepted in the URL, because URLs end up in proxy logs. The socket closes with 4401 when the
    token expires; the client refreshes and reconnects.
    """
    state = ws.app.state
    origin = ws.headers.get("origin")
    if origin is not None and origin not in state.settings.cors_origins:
        await ws.close(WS_UNTRUSTED_ORIGIN)
        return
    await ws.accept()
    try:
        async with asyncio.timeout(WS_AUTH_TIMEOUT_S):
            hello = json.loads(await ws.receive_text())
        if hello["type"] != "auth":
            raise ValueError("first message must be auth")
        principal: Principal = await state.auth_service.authenticate(hello["access_token"])
    except WebSocketDisconnect:
        return
    except (TimeoutError, AppError, ValueError, KeyError, TypeError):
        await ws.close(WS_UNAUTHENTICATED)
        return

    expires_at = principal.access_expires_at or datetime.now(UTC)

    async def forward() -> None:
        async with state.redis.pubsub() as pubsub:
            await pubsub.subscribe(realtime_channel(principal.org_id))
            await ws.send_json({"type": "ready"})
            last_sent = time.monotonic()
            while True:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                event = visible_event(message["data"], principal) if message else None
                if event is not None:
                    await ws.send_json(event)
                    last_sent = time.monotonic()
                elif time.monotonic() - last_sent > WS_PING_S:
                    await ws.send_json({"type": "ping"})
                    last_sent = time.monotonic()

    async def drain() -> None:
        # Client messages are ignored. Reading them is how a disconnect is noticed.
        while (await ws.receive())["type"] != "websocket.disconnect":
            pass
        raise WebSocketDisconnect

    async def expire() -> None:
        await asyncio.sleep((expires_at - datetime.now(UTC)).total_seconds())

    tasks = {asyncio.create_task(job()) for job in (forward, drain, expire)}
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        failure = next((t.exception() for t in done if t.exception() is not None), None)
        if isinstance(failure, WebSocketDisconnect):
            return
        if failure is not None:
            log.error("realtime socket failed", extra=describe_exception(failure))
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await ws.close(WS_UNAUTHENTICATED if failure is None else 1011)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


# --------------------------------------------------------------------------- application

async def verify_dependencies(engine: AsyncEngine, redis: Redis, *, production: bool) -> None:
    down = [
        name for name, ok in (
            ("PostgreSQL", await check_database(engine)), ("Redis", await check_redis(redis))
        ) if not ok
    ]
    if down:
        raise RuntimeError(f"Cannot start: {' and '.join(down)} unreachable")
    async with engine.connect() as conn:
        bypasses_rls = await conn.scalar(sa.text(
            "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
        ))
    if bypasses_rls:
        message = "The database role bypasses row-level security, so tenants are not isolated"
        if production:
            raise RuntimeError(message)
        log.warning(message, extra={"check": "rls"})


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    state = app.state
    try:
        await verify_dependencies(
            state.engine, state.redis, production=state.settings.production
        )
        log.info("started")
        yield
    finally:
        await state.http.aclose()
        await state.redis.aclose()
        await state.engine.dispose()


def mount_routers(app: FastAPI) -> None:
    """Mount every ``app.api.v1`` module that has a ``router``. Import errors are not hidden."""
    for info in sorted(pkgutil.iter_modules(api_v1.__path__), key=lambda m: m.name):
        module = importlib.import_module(f"{api_v1.__name__}.{info.name}")
        router = getattr(module, "router", None)
        if isinstance(router, APIRouter):
            app.include_router(router, prefix="/api/v1")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)

    # Neither client connects until first use; lifespan checks them.
    engine = create_async_engine(
        settings.database_url, pool_size=10, max_overflow=10, pool_pre_ping=True,
        pool_timeout=10, hide_parameters=True,  # keeps bound values out of error text
    )
    redis = Redis.from_url(
        settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=5
    )
    http = httpx.AsyncClient(timeout=10)

    app = FastAPI(
        title="NirmaanOps API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None if settings.production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.production else "/openapi.json",
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.redis = redis
    app.state.http = http
    app.state.application = build_application(settings, engine, http)
    app.state.whatsapp_gateway = CloudGateway(
        settings.whatsapp_verify_token, settings.whatsapp_app_secret,
        simulator=settings.wa_simulator_enabled and not settings.production,
    )
    app.state.auth_service = PostgresAuthService(engine, redis, settings.auth, http)
    app.state.auth_http = AuthHttpConfig(
        frontend_url=settings.frontend_url,
        allowed_origins=frozenset(settings.cors_origins),
        cookie_secure=settings.cookie_secure,
        cookie_samesite=settings.cookie_samesite,
    )

    app.add_exception_handler(AppError, handle_expected)
    app.add_exception_handler(DomainError, handle_domain)
    app.add_exception_handler(RequestValidationError, handle_validation)
    app.add_exception_handler(HTTPException, handle_http)

    # Last added runs first: CORS, then request context, then rate limit. That way 429 and 500
    # responses also carry CORS headers and a request id.
    app.add_middleware(
        RateLimitMiddleware, redis=redis, default=settings.rate_limit_per_minute,
        sensitive=settings.auth_rate_limit_per_minute,
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Idempotent-Replayed", "Retry-After"],
        max_age=600,
    )

    app.include_router(health)
    app.include_router(realtime, prefix="/api/v1")
    if settings.storage == "local":
        app.include_router(local_files, prefix="/api/v1")
    mount_routers(app)
    return app
