"""Login, sessions, users, preferences and organisation settings."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Header, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import ConfigDict, Field, SecretStr, StringConstraints

from app.api.deps import CurrentPrincipal, read, write
from app.application import identity
from app.application.errors import AppError, unauthenticated
from app.application.ports import AuthService, IssuedSession
from app.application.principal import Principal
from app.application.schemas import Phone, Role, Strict

REFRESH_COOKIE = "nirmaan_refresh"
OAUTH_COOKIE = "nirmaan_oauth_state"
COOKIE_PATH = "/api/v1/auth"


@dataclass(frozen=True, slots=True)
class AuthHttpConfig:
    """Browser-facing settings, supplied by ``app.main``."""

    frontend_url: str
    allowed_origins: frozenset[str]
    cookie_secure: bool = True
    cookie_samesite: Literal["strict", "lax", "none"] = "strict"


# --------------------------------------------------------------------------- schemas

class SecretBody(Strict):
    """Secrets are taken exactly as typed, so a trailing space in a password counts."""

    model_config = ConfigDict(str_strip_whitespace=False)

    # SecretStr keeps the value out of repr() and tracebacks.
    secret: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class EnrolRequest(SecretBody):
    enrol_code: Annotated[str, StringConstraints(min_length=1, max_length=300)]


class LoginRequest(SecretBody):
    phone: Phone


class MeResponse(Strict):
    id: UUID
    org_id: UUID
    full_name: str
    role: Role
    site_scope_ids: list[UUID]
    org_wide: bool
    can_view_financials: bool

    @classmethod
    def of(cls, principal: Principal) -> MeResponse:
        return cls.model_validate({
            "id": principal.user_id,
            "org_id": principal.org_id,
            "full_name": principal.full_name,
            "role": principal.role,
            "site_scope_ids": list(principal.site_scope_ids),
            "org_wide": principal.org_wide,
            "can_view_financials": principal.can_view_financials,
        })


class SessionResponse(Strict):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_at: datetime
    user: MeResponse


class ProvidersResponse(Strict):
    google_oauth_enabled: bool


# --------------------------------------------------------------------------- dependencies

def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def get_http_config(request: Request) -> AuthHttpConfig:
    return request.app.state.auth_http


Service = Annotated[AuthService, Depends(get_auth_service)]
HttpConfig = Annotated[AuthHttpConfig, Depends(get_http_config)]


def require_trusted_origin(
    config: HttpConfig, origin: Annotated[str | None, Header()] = None
) -> None:
    """CSRF guard for routes that act on the refresh cookie.

    Browsers always send Origin on POST. Clients that send none cannot be tricked into
    attaching someone else's cookie.
    """
    if origin is not None and origin not in config.allowed_origins:
        raise AppError(
            403, "UNTRUSTED_ORIGIN", "This request came from an unknown site.",
            "error.auth.untrusted_origin",
        )


# --------------------------------------------------------------------------- helpers

def _set_refresh_cookie(
    response: Response, config: AuthHttpConfig, session: IssuedSession
) -> None:
    response.set_cookie(
        REFRESH_COOKIE, session.refresh_token,
        # The database driver returns a ZoneInfo zone; the cookie writer accepts only UTC itself.
        expires=session.refresh_expires_at.astimezone(UTC),
        path=COOKIE_PATH, httponly=True, secure=config.cookie_secure,
        samesite=config.cookie_samesite,
    )


def _session_response(
    response: Response, config: AuthHttpConfig, session: IssuedSession
) -> SessionResponse:
    _set_refresh_cookie(response, config, session)
    response.headers["Cache-Control"] = "no-store"
    return SessionResponse(
        access_token=session.access_token,
        expires_at=session.principal.access_expires_at or datetime.now(UTC),
        user=MeResponse.of(session.principal),
    )


# --------------------------------------------------------------------------- routes

router = APIRouter(tags=["auth"])


@router.post("/auth/enrol", status_code=201)
async def enrol(
    body: EnrolRequest, response: Response, service: Service, config: HttpConfig
) -> SessionResponse:
    """Trade a one-time QR code for a first PIN (field) or password (cockpit), and log in."""
    session = await service.enrol(
        enrol_code=body.enrol_code, secret=body.secret.get_secret_value()
    )
    return _session_response(response, config, session)


@router.post("/auth/login")
async def login(
    body: LoginRequest, response: Response, service: Service, config: HttpConfig
) -> SessionResponse:
    session = await service.login(phone=body.phone, secret=body.secret.get_secret_value())
    return _session_response(response, config, session)


@router.post("/auth/refresh", dependencies=[Depends(require_trusted_origin)])
async def refresh(
    response: Response, service: Service, config: HttpConfig,
    token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> SessionResponse:
    """Rotate the refresh cookie. Presenting an already-used cookie revokes the session, so the
    frontend must allow only one refresh at a time across all its tabs."""
    if token is None:
        raise unauthenticated()
    return _session_response(response, config, await service.refresh(refresh_token=token))


@router.post("/auth/logout", status_code=204, dependencies=[Depends(require_trusted_origin)])
async def logout(
    service: Service, config: HttpConfig,
    token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> Response:
    await service.logout(refresh_token=token)
    response = Response(status_code=204)
    response.delete_cookie(
        REFRESH_COOKIE, path=COOKIE_PATH, httponly=True, secure=config.cookie_secure,
        samesite=config.cookie_samesite,
    )
    return response


@router.get("/auth/providers")
async def providers(service: Service) -> ProvidersResponse:
    return ProvidersResponse(google_oauth_enabled=service.google_enabled)


@router.get("/auth/google/start", status_code=303, response_class=RedirectResponse)
async def google_start(service: Service, config: HttpConfig) -> RedirectResponse:
    url, state = await service.google_start()
    response = RedirectResponse(url, status_code=303, headers={"Cache-Control": "no-store"})
    # Lax, not Strict: Google's redirect back to us is a cross-site navigation.
    response.set_cookie(
        OAUTH_COOKIE, state, max_age=600, path=COOKIE_PATH, httponly=True,
        secure=config.cookie_secure, samesite="lax",
    )
    return response


@router.get("/auth/google/callback", status_code=303, response_class=RedirectResponse)
async def google_callback(
    service: Service, config: HttpConfig,
    code: Annotated[str | None, Query(max_length=2048)] = None,
    state: Annotated[str | None, Query(max_length=256)] = None,
    cookie_state: Annotated[str | None, Cookie(alias=OAUTH_COOKIE)] = None,
) -> RedirectResponse:
    """Set the refresh cookie and return to the frontend, which then calls ``/auth/refresh``.

    No token ever appears in a URL. ``config.frontend_url`` is fixed, so this is not an open
    redirect.
    """
    session: IssuedSession | None = None
    error = "GOOGLE_LOGIN_FAILED"
    state_ok = (
        state is not None and cookie_state is not None
        and hmac.compare_digest(state.encode(), cookie_state.encode())
    )
    if code is not None and state is not None and state_ok:
        try:
            session = await service.google_finish(code=code, state=state)
        except AppError as exc:
            error = exc.code
    target = "/auth/callback" if session is not None else f"/login?error={error}"
    response = RedirectResponse(
        config.frontend_url + target, status_code=303,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )
    response.delete_cookie(
        OAUTH_COOKIE, path=COOKIE_PATH, httponly=True, secure=config.cookie_secure, samesite="lax"
    )
    if session is not None:
        _set_refresh_cookie(response, config, session)
    return response


@router.get("/me")
async def me(principal: CurrentPrincipal) -> MeResponse:
    return MeResponse.of(principal)


write(router, "POST", "/users", "user.create", 201)
read(router, "/users", identity.list_users)
write(router, "POST", "/users/{user_id}/enrolment", "user.reset_access")
read(router, "/preferences", identity.preferences)
write(router, "PATCH", "/preferences", "preferences.update")
read(router, "/settings/assumptions", identity.assumptions)
write(router, "PATCH", "/settings/assumptions", "settings.assumptions.update")
write(router, "PUT", "/settings/tally-map", "settings.tally_map.replace")
