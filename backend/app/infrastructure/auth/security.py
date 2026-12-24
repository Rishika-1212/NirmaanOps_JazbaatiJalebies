"""Credentials, tokens and sessions.

Two ``SECURITY DEFINER`` functions, ``auth_lookup`` and ``auth_lookup_google``, are the only reads
made before a tenant is known. They return a user id and an org id, nothing else. Everything after
that runs with ``app.org_id`` set for the transaction, so row-level security applies.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID, uuid4

import httpx
import jwt
import sqlalchemy as sa
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.application.context import DEFAULT_ASSUMPTIONS, DEFAULT_PREFERENCES
from app.application.errors import AppError, unauthenticated
from app.application.ports import IssuedSession
from app.application.principal import COCKPIT_ROLES, FIELD_ROLES, Principal
from app.domain.common import plain
from app.infrastructure.db.schema import (
    auth_sessions,
    enrolments,
    orgs,
    refresh_tokens,
    users,
)
from app.infrastructure.db.schema import metadata as schema
from app.infrastructure.db.store import bind_tenant

change_events = schema.tables["change_events"]

ACCESS_TTL = timedelta(minutes=15)
FIELD_SESSION_TTL = timedelta(days=30)
COCKPIT_SESSION_TTL = timedelta(hours=12)
OAUTH_STATE_TTL = timedelta(minutes=10)
LOCKOUT = timedelta(minutes=15)
MAX_FAILED_ATTEMPTS = 5

JWT_ISSUER = "nirmaanops"
JWT_AUDIENCE = "nirmaanops-api"

GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")

# --------------------------------------------------------------------------- types

def _bad_credentials() -> AppError:
    # One message for unknown phone, wrong secret, locked, invited and disabled accounts. It
    # states the lock rule so a locked-out user knows what to do without it revealing anything.
    return AppError(
        401, "INVALID_CREDENTIALS",
        "Phone number or PIN/password is incorrect. "
        "After 5 wrong tries, login is locked for 15 minutes.",
        "error.auth.invalid_credentials",
    )


@dataclass(frozen=True, slots=True)
class AuthSettings:
    jwt_secret: str = field(repr=False)
    google_client_id: str | None = None
    google_client_secret: str | None = field(default=None, repr=False)
    google_redirect_uri: str | None = None

    def __post_init__(self) -> None:
        if len(self.jwt_secret.encode()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 bytes")
        google = (self.google_client_id, self.google_client_secret, self.google_redirect_uri)
        if any(google) and not all(google):
            raise ValueError(
                "Set all of GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and GOOGLE_REDIRECT_URI, or none"
            )

    @property
    def google_enabled(self) -> bool:
        return self.google_client_id is not None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> AuthSettings:
        return cls(
            jwt_secret=env.get("JWT_SECRET", ""),
            google_client_id=env.get("GOOGLE_CLIENT_ID") or None,
            google_client_secret=env.get("GOOGLE_CLIENT_SECRET") or None,
            google_redirect_uri=env.get("GOOGLE_REDIRECT_URI") or None,
        )


# --------------------------------------------------------------------------- secrets and tokens

_hasher = PasswordHasher()  # Argon2id, RFC 9106 low-memory profile
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


async def hash_secret(secret: str) -> str:
    return await asyncio.to_thread(_hasher.hash, secret)


async def verify_secret(stored_hash: str | None, secret: str) -> bool:
    """Always does one Argon2 verification, so timing does not reveal whether a user exists."""

    def check() -> bool:
        try:
            _hasher.verify(stored_hash or _DUMMY_HASH, secret)
        except (VerificationError, InvalidHashError):
            return False
        return stored_hash is not None

    return await asyncio.to_thread(check)


def check_secret_policy(role: str, secret: str, phone: str) -> None:
    def weak(message: str, speak_key: str) -> AppError:
        return AppError(422, "WEAK_SECRET", message, speak_key)

    if role in FIELD_ROLES:
        if not re.fullmatch(r"[0-9]{6}", secret):
            raise weak("Choose a PIN of exactly 6 digits.", "error.auth.pin_format")
        steps = {(int(b) - int(a)) % 10 for a, b in zip(secret, secret[1:], strict=False)}
        if len(steps) == 1 and steps <= {0, 1, 9} or secret == phone[-6:]:
            raise weak(
                "That PIN is too easy to guess. Avoid repeats, sequences and your phone number.",
                "error.auth.pin_weak",
            )
        return
    if len(secret) < 12:
        raise weak("Use a password of at least 12 characters.", "error.auth.password_short")
    if len(set(secret)) < 5 or phone.lstrip("+") in secret:
        raise weak("That password is too easy to guess.", "error.auth.password_weak")


def _digest(value: str) -> bytes:
    # Fine for 256-bit random tokens. PINs and passwords go through Argon2id instead.
    return hashlib.sha256(value.encode()).digest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _split_token(token: str, prefix: str) -> tuple[UUID, UUID]:
    """Read ``prefix.org_id.record_id.secret``.

    The ids are routing hints only. Nothing is trusted until the token's hash matches.
    """
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != prefix:
        raise ValueError("malformed token")
    return UUID(parts[1]), UUID(parts[2])


class HmacCodes:
    """One-time codes derived from the server key, so they never need to be stored."""

    def __init__(self, key: str) -> None:
        self._key = key.encode()

    def _mac(self, purpose: str, id: UUID) -> bytes:
        return hmac.new(self._key, f"{purpose}:{id}".encode(), "sha256").digest()

    def enrolment(self, org_id: UUID, enrolment_id: UUID) -> str:
        return f"nme1.{org_id}.{enrolment_id}.{_b64(self._mac('enrolment', enrolment_id))}"

    def otp(self, handshake_id: UUID) -> str:
        return f"{int.from_bytes(self._mac('otp', handshake_id)) % 1_000_000:06d}"

    def digest(self, value: str) -> bytes:
        """Keyed, so a leaked table cannot be searched for a six-digit code."""
        return hmac.new(self._key, value.encode(), "sha256").digest()


# --------------------------------------------------------------------------- service

class PostgresAuthService:
    def __init__(
        self, engine: AsyncEngine, redis: Redis, settings: AuthSettings, http: httpx.AsyncClient,
        *, clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._engine = engine
        self._redis = redis
        self._settings = settings
        self._http = http
        self._now = clock
        self._codes = HmacCodes(settings.jwt_secret)

    @property
    def google_enabled(self) -> bool:
        return self._settings.google_enabled

    @asynccontextmanager
    async def tenant_tx(self, org_id: UUID) -> AsyncIterator[AsyncConnection]:
        """One transaction bound to one tenant. Commits on success, rolls back on any exception."""
        async with self._engine.begin() as conn:
            await bind_tenant(conn, org_id)
            yield conn

    # ---- onboarding, enrolment, login, sessions

    async def onboard(
        self, *, org_name: str, industry_template: str, payroll_cycle: str,
        voice_lang: str, owner_name: str, owner_phone: str, owner_secret: str,
    ) -> IssuedSession:
        """Create a new organisation and its first OWNER account, then start a session."""
        check_secret_policy("OWNER", owner_secret, owner_phone)
        secret_hash = await hash_secret(owner_secret)
        now = self._now()
        org_id, user_id = uuid4(), uuid4()
        payroll_day = 1 if payroll_cycle == "MONTHLY" else 6
        preferences = {**DEFAULT_PREFERENCES, "language": voice_lang, "locale": "hi" if voice_lang == "hinglish" else voice_lang}
        assumptions = dict(DEFAULT_ASSUMPTIONS)
        phone_exists = AppError(
            409, "PHONE_EXISTS",
            "An account with this mobile number already exists. Please log in instead.",
            "error.auth.phone_exists",
        )
        try:
            async with self._engine.begin() as conn:
                existing = (
                    await conn.execute(
                        sa.text("SELECT user_id FROM auth_lookup(:phone)"),
                        {"phone": owner_phone},
                    )
                ).one_or_none()
                if existing is not None:
                    raise phone_exists
                await bind_tenant(conn, org_id)
                await conn.execute(
                    orgs.insert().values(
                        id=org_id, name=org_name, payroll_cycle=payroll_cycle,
                        payroll_day=payroll_day, assumptions=assumptions, tally_map={},
                        created_at=now,
                    )
                )
                await conn.execute(
                    users.insert().values(
                        id=user_id, org_id=org_id, full_name=owner_name,
                        phone=owner_phone, role="OWNER", site_scope_ids=[],
                        status="ACTIVE", secret_hash=secret_hash,
                        failed_attempts=0, locked_until=None,
                        preferences=preferences, created_at=now, updated_at=now,
                    )
                )
                await self._audit(
                    conn, org_id, user_id, "org.onboard", "org", org_id, now,
                    after={
                        "name": org_name,
                        "industry_template": industry_template,
                        "payroll_cycle": payroll_cycle,
                        "voice_lang": voice_lang,
                        "owner_role": "OWNER",
                    },
                )
                user = (
                    await conn.execute(sa.select(users).where(users.c.id == user_id))
                ).one()
                return await self._open_session(conn, user, "ONBOARDING", now)
        except IntegrityError as exc:
            sqlstate = getattr(exc.orig, "sqlstate", None) or getattr(
                getattr(exc.orig, "__cause__", None), "sqlstate", None
            )
            if sqlstate == "23505" or "users_phone_key" in str(exc):
                raise phone_exists from None
            raise

    async def enrol(self, *, enrol_code: str, secret: str) -> IssuedSession:
        invalid = AppError(
            401, "ENROLMENT_INVALID",
            "This QR code is invalid, already used or expired. Ask for a new one.",
            "error.auth.enrolment_invalid",
        )
        try:
            org_id, enrolment_id = _split_token(enrol_code, "nme1")
        except ValueError:
            raise invalid from None

        now = self._now()
        async with self.tenant_tx(org_id) as conn:
            this_code = (enrolments.c.id == enrolment_id) & (enrolments.c.org_id == org_id)
            row = (await conn.execute(sa.select(enrolments).where(this_code))).one_or_none()
            if (
                row is None
                or not hmac.compare_digest(bytes(row.code_hash), self._codes.digest(enrol_code))
                or row.expires_at <= now
            ):
                raise invalid
            # User first, then enrolment: the same lock order as reissuing an invite.
            user = await self._lock_user(conn, org_id, row.user_id)
            used_at = await conn.scalar(
                sa.select(enrolments.c.used_at).where(this_code).with_for_update()
            )
            if user is None or user.status != "INVITED" or used_at is not None:
                raise invalid

            # A weak secret raises here and rolls back, so the code can be tried again.
            check_secret_policy(user.role, secret, user.phone)
            await conn.execute(
                users.update().where(users.c.id == user.id).values(
                    status="ACTIVE", secret_hash=await hash_secret(secret),
                    failed_attempts=0, locked_until=None, updated_at=now,
                )
            )
            await conn.execute(
                enrolments.update().where(enrolments.c.id == row.id).values(used_at=now)
            )
            await self._audit(
                conn, org_id, user.id, "auth.enrol", "user", user.id, now,
                before={"status": "INVITED"}, after={"status": "ACTIVE"},
            )
            return await self._open_session(conn, user, "ENROLMENT", now)

    async def login(self, *, phone: str, secret: str) -> IssuedSession:
        session: IssuedSession | None = None
        now = self._now()
        async with self._engine.begin() as conn:
            found = (
                await conn.execute(
                    sa.text("SELECT user_id, org_id FROM auth_lookup(:phone)"), {"phone": phone}
                )
            ).one_or_none()
            user = None
            if found is not None:
                await bind_tenant(conn, found.org_id)
                # The row lock makes parallel guesses count one by one.
                user = await self._lock_user(conn, found.org_id, found.user_id)

            matches = await verify_secret(user.secret_hash if user else None, secret)
            if user is not None and user.status == "ACTIVE":
                locked = user.locked_until is not None and user.locked_until > now
                if matches and not locked:
                    values: dict[str, Any] = {"failed_attempts": 0, "locked_until": None}
                    if _hasher.check_needs_rehash(user.secret_hash):
                        values["secret_hash"] = await hash_secret(secret)
                    await conn.execute(users.update().where(users.c.id == user.id).values(values))
                    session = await self._open_session(conn, user, "SECRET", now)
                elif not locked:
                    await self._count_failure(conn, user, now)
        # Raised after the transaction so the failed attempt is committed, not rolled back.
        if session is None:
            raise _bad_credentials()
        return session

    async def _count_failure(self, conn: AsyncConnection, user: Any, now: datetime) -> None:
        attempts = user.failed_attempts + 1
        locking = attempts >= MAX_FAILED_ATTEMPTS
        locked_until = now + LOCKOUT if locking else None
        await conn.execute(
            users.update().where(users.c.id == user.id).values(
                failed_attempts=0 if locking else attempts, locked_until=locked_until
            )
        )
        if locking:
            await self._audit(
                conn, user.org_id, None, "auth.lockout", "user", user.id, now,
                after={"locked_until": locked_until},
            )

    async def refresh(self, *, refresh_token: str) -> IssuedSession:
        try:
            org_id, session_id = _split_token(refresh_token, "nmr1")
        except ValueError:
            raise unauthenticated() from None

        issued: IssuedSession | None = None
        now = self._now()
        async with self.tenant_tx(org_id) as conn:
            session = (
                await conn.execute(
                    sa.select(auth_sessions)
                    .where(auth_sessions.c.id == session_id, auth_sessions.c.org_id == org_id)
                    .with_for_update()
                )
            ).one_or_none()
            token = None
            if session is not None:
                token = (
                    await conn.execute(
                        sa.select(refresh_tokens).where(
                            refresh_tokens.c.session_id == session_id,
                            refresh_tokens.c.token_hash == _digest(refresh_token),
                        )
                    )
                ).one_or_none()
            if (
                session is not None and token is not None
                and session.revoked_at is None and session.expires_at > now
            ):
                if token.used_at is not None:
                    await self._revoke(conn, session, "REFRESH_REUSE", now)
                else:
                    user = await self._lock_user(conn, org_id, session.user_id)
                    if user is not None and user.status == "ACTIVE":
                        await conn.execute(
                            refresh_tokens.update()
                            .where(refresh_tokens.c.id == token.id)
                            .values(used_at=now)
                        )
                        issued = await self._issue(conn, user, session.id, session.expires_at, now)
        # Raised after the transaction so a reuse revocation is committed.
        if issued is None:
            raise unauthenticated()
        return issued

    async def logout(self, *, refresh_token: str | None) -> None:
        """Safe to repeat: a missing, stale or forged token is ignored."""
        if refresh_token is None:
            return
        try:
            org_id, session_id = _split_token(refresh_token, "nmr1")
        except ValueError:
            return
        async with self.tenant_tx(org_id) as conn:
            session = (
                await conn.execute(
                    sa.select(auth_sessions)
                    .join(refresh_tokens, refresh_tokens.c.session_id == auth_sessions.c.id)
                    .where(
                        auth_sessions.c.id == session_id,
                        auth_sessions.c.org_id == org_id,
                        auth_sessions.c.revoked_at.is_(None),
                        refresh_tokens.c.token_hash == _digest(refresh_token),
                    )
                    .with_for_update(of=auth_sessions)
                )
            ).one_or_none()
            if session is not None:
                await self._revoke(conn, session, "LOGOUT", self._now())

    async def authenticate(self, access_token: str) -> Principal:
        """Verify the JWT, then load role and scope live so revocations apply at once."""
        try:
            claims = jwt.decode(
                access_token, self._settings.jwt_secret, algorithms=["HS256"],
                audience=JWT_AUDIENCE, issuer=JWT_ISSUER,
                options={"require": ["exp", "iat", "sub", "org", "sid"], "verify_exp": False,
                         "verify_iat": False},
            )
            user_id, org_id, session_id = (UUID(claims[k]) for k in ("sub", "org", "sid"))
            expires_at = datetime.fromtimestamp(int(claims["exp"]), UTC)
        except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
            raise unauthenticated() from None
        now = self._now()  # expiry is checked here so the injected clock governs it
        if expires_at <= now:
            raise unauthenticated()

        async with self.tenant_tx(org_id) as conn:
            user = (
                await conn.execute(
                    sa.select(users)
                    .join(auth_sessions, auth_sessions.c.user_id == users.c.id)
                    .where(
                        users.c.id == user_id,
                        users.c.org_id == org_id,
                        users.c.status == "ACTIVE",
                        auth_sessions.c.id == session_id,
                        auth_sessions.c.revoked_at.is_(None),
                        auth_sessions.c.expires_at > now,
                    )
                )
            ).one_or_none()
        if user is None:
            raise unauthenticated()
        return self._principal(user, session_id, expires_at)

    # ---- Google OAuth (authorization code + PKCE)

    async def google_start(self) -> tuple[str, str]:
        """Return ``(authorize_url, state)``. The router also binds ``state`` to a cookie."""
        self._require_google()
        state, nonce, verifier = (secrets.token_urlsafe(48) for _ in range(3))
        await self._redis.set(
            f"oauth:google:{state}", json.dumps({"nonce": nonce, "verifier": verifier}),
            ex=int(OAUTH_STATE_TTL.total_seconds()),
        )
        query = urlencode({
            "client_id": self._settings.google_client_id,
            "redirect_uri": self._settings.google_redirect_uri,
            "response_type": "code",
            "scope": "openid email",
            "state": state,
            "nonce": nonce,
            "code_challenge": _b64(_digest(verifier)),
            "code_challenge_method": "S256",
            "prompt": "select_account",
        })
        return f"{GOOGLE_AUTHORIZE_URL}?{query}", state

    async def google_finish(self, *, code: str, state: str) -> IssuedSession:
        self._require_google()
        failed = AppError(
            401, "GOOGLE_LOGIN_FAILED", "Google login did not complete. Please try again.",
            "error.auth.google_failed",
        )
        stored = await self._redis.getdel(f"oauth:google:{state}")
        if stored is None:
            raise failed
        pending = json.loads(stored)
        try:
            claims = await self._google_claims(code, pending["verifier"], pending["nonce"])
        except (httpx.HTTPError, jwt.PyJWTError, KeyError, ValueError, TypeError):
            raise failed from None
        if claims.get("email_verified") is not True:
            raise failed

        subject, email = str(claims["sub"]), str(claims.get("email", ""))
        now = self._now()
        async with self._engine.begin() as conn:
            found = (
                await conn.execute(
                    sa.text("SELECT user_id, org_id FROM auth_lookup_google(:sub, :email)"),
                    {"sub": subject, "email": email},
                )
            ).one_or_none()
            user = None
            if found is not None:
                await bind_tenant(conn, found.org_id)
                user = await self._lock_user(conn, found.org_id, found.user_id)
            if (
                user is None or user.status != "ACTIVE" or user.role not in COCKPIT_ROLES
                or user.google_sub not in (None, subject)
            ):
                raise AppError(
                    403, "GOOGLE_NOT_LINKED",
                    "This Google account is not linked to an active NirmaanOps login.",
                    "error.auth.google_not_linked",
                )
            if user.google_sub is None:
                await conn.execute(
                    users.update().where(users.c.id == user.id)
                    .values(google_sub=subject, updated_at=now)
                )
                await self._audit(
                    conn, user.org_id, user.id, "auth.google_link", "user", user.id, now,
                    after={"google_linked": True},
                )
            return await self._open_session(conn, user, "GOOGLE", now)

    def _require_google(self) -> None:
        if not self.google_enabled:
            raise AppError(
                404, "GOOGLE_OAUTH_DISABLED", "Google login is not enabled.",
                "error.auth.google_disabled",
            )

    async def _google_claims(self, code: str, verifier: str, nonce: str) -> dict[str, Any]:
        response = await self._http.post(GOOGLE_TOKEN_URL, data={
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "client_id": self._settings.google_client_id,
            "client_secret": self._settings.google_client_secret,
            "redirect_uri": self._settings.google_redirect_uri,
        })
        response.raise_for_status()
        id_token = response.json()["id_token"]
        keys = await self._http.get(GOOGLE_JWKS_URL)
        keys.raise_for_status()
        key_id = jwt.get_unverified_header(id_token)["kid"]
        jwk = next((k for k in keys.json()["keys"] if k["kid"] == key_id), None)
        if jwk is None:
            raise ValueError("unknown signing key")
        claims: dict[str, Any] = jwt.decode(
            id_token, jwt.PyJWK(jwk, algorithm="RS256").key, algorithms=["RS256"],
            audience=self._settings.google_client_id, issuer=GOOGLE_ISSUERS, leeway=30,
            options={"require": ["exp", "iat", "sub", "aud", "iss", "nonce"]},
        )
        if not hmac.compare_digest(str(claims["nonce"]).encode(), nonce.encode()):
            raise ValueError("nonce mismatch")
        return claims

    # ---- helpers

    @staticmethod
    async def _lock_user(conn: AsyncConnection, org_id: UUID, user_id: UUID) -> Any:
        return (
            await conn.execute(
                sa.select(users)
                .where(users.c.id == user_id, users.c.org_id == org_id)
                .with_for_update()
            )
        ).one_or_none()

    async def _open_session(
        self, conn: AsyncConnection, user: Any, method: str, now: datetime
    ) -> IssuedSession:
        ttl = FIELD_SESSION_TTL if user.role in FIELD_ROLES else COCKPIT_SESSION_TTL
        session_id, expires_at = uuid4(), now + ttl
        await conn.execute(auth_sessions.insert().values(
            id=session_id, org_id=user.org_id, user_id=user.id, method=method,
            created_at=now, expires_at=expires_at,
        ))
        return await self._issue(conn, user, session_id, expires_at, now)

    async def _issue(
        self, conn: AsyncConnection, user: Any, session_id: UUID, session_expires_at: datetime,
        now: datetime,
    ) -> IssuedSession:
        refresh_token = f"nmr1.{user.org_id}.{session_id}.{secrets.token_urlsafe(32)}"
        await conn.execute(refresh_tokens.insert().values(
            id=uuid4(), org_id=user.org_id, session_id=session_id,
            token_hash=_digest(refresh_token), created_at=now,
        ))
        access_expires_at = min(now + ACCESS_TTL, session_expires_at)
        access_token = jwt.encode(
            {
                "iss": JWT_ISSUER, "aud": JWT_AUDIENCE, "sub": str(user.id),
                "org": str(user.org_id), "sid": str(session_id), "jti": str(uuid4()),
                "iat": now, "exp": access_expires_at,
            },
            self._settings.jwt_secret, algorithm="HS256",
        )
        return IssuedSession(
            principal=self._principal(user, session_id, access_expires_at),
            access_token=access_token, refresh_token=refresh_token,
            refresh_expires_at=session_expires_at,
        )

    @staticmethod
    def _principal(user: Any, session_id: UUID, access_expires_at: datetime) -> Principal:
        return Principal(
            user_id=user.id, org_id=user.org_id, session_id=session_id, full_name=user.full_name,
            role=user.role, site_scope_ids=tuple(user.site_scope_ids),
            access_expires_at=access_expires_at,
        )

    async def _revoke(
        self, conn: AsyncConnection, session: Any, reason: str, now: datetime
    ) -> None:
        await conn.execute(
            auth_sessions.update().where(auth_sessions.c.id == session.id)
            .values(revoked_at=now, revoke_reason=reason)
        )
        await self._audit(
            conn, session.org_id, session.user_id, "auth.session_revoke", "auth_session",
            session.id, now, after={"reason": reason},
        )

    @staticmethod
    async def _audit(
        conn: AsyncConnection, org_id: UUID, actor_id: UUID | None, command: str,
        entity_type: str, entity_id: UUID, occurred_at: datetime,
        before: Mapping[str, Any] | None = None, after: Mapping[str, Any] | None = None,
    ) -> None:
        await conn.execute(change_events.insert().values(
            id=uuid4(), org_id=org_id, actor_id=actor_id, command=command,
            trigger_src="auth", entity_type=entity_type, entity_id=entity_id,
            before_json=plain(before) if before is not None else sa.null(),
            after_json=plain(after) if after is not None else sa.null(),
            occurred_at=occurred_at,
        ))
