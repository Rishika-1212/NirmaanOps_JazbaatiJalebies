"""Real PostgreSQL and Redis for integration tests.

Set ``TEST_ADMIN_DATABASE_URL`` (may create tables), ``TEST_DATABASE_URL`` (a login role that
cannot bypass row-level security) and ``TEST_REDIS_URL``. The test database's public schema and
the Redis database are wiped. Without these variables the tests that need them are skipped.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import pytest
import redis
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.application.context import IST
from app.config import Settings
from app.infrastructure.auth.security import _hasher
from app.infrastructure.db import schema as s
from app.infrastructure.db.bootstrap import create_schema, sync_url
from app.main import create_app

ORIGIN = "https://app.example.com"
API = "/api/v1"
SECRET = "correct horse 1"
SECRET_HASH = _hasher.hash(SECRET)
NEEDED = ("TEST_ADMIN_DATABASE_URL", "TEST_DATABASE_URL", "TEST_REDIS_URL")


def env(tmp: Any, **extra: str) -> dict[str, str]:
    return {
        "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "REDIS_URL": os.environ["TEST_REDIS_URL"],
        "JWT_SECRET": "t" * 40, "CORS_ALLOWED_ORIGINS": ORIGIN, "ENVIRONMENT": "test",
        "AUTH_RATE_LIMIT_PER_MINUTE": "100000", "RATE_LIMIT_PER_MINUTE": "100000",
        "PUBLIC_API_URL": "https://api.example.com", "LOCAL_STORAGE_DIR": str(tmp),
        "WHATSAPP_VERIFY_TOKEN": "verify-me", "WHATSAPP_APP_SECRET": "app-secret", **extra,
    }


@pytest.fixture(scope="session")
def admin() -> sa.Engine:
    if any(not os.environ.get(n) for n in NEEDED):
        pytest.skip(f"set {', '.join(NEEDED)} to run integration tests")
    return sa.create_engine(sync_url(os.environ["TEST_ADMIN_DATABASE_URL"]))


@pytest.fixture(scope="session")
def _schema(admin: sa.Engine) -> None:
    role = urlsplit(os.environ["TEST_DATABASE_URL"]).username
    assert role
    with admin.begin() as conn:
        conn.exec_driver_sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        create_schema(conn, role)


def today() -> date:
    return datetime.now(UTC).astimezone(IST).date()


@dataclass
class World:
    """One organisation, and a client that can act as any of its users."""

    admin: sa.Engine
    client: TestClient
    org_id: uuid.UUID = field(default_factory=uuid.uuid4)
    tokens: dict[str, str] = field(default_factory=dict)
    users: dict[str, uuid.UUID] = field(default_factory=dict)
    phones: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        with self.admin.begin() as conn:
            conn.execute(s.orgs.insert().values(id=self.org_id, name="Org"))
        self.add_user("owner", "OWNER")

    def add_user(self, name: str, role: str, *sites: str) -> None:
        self.users[name] = uuid.uuid4()
        self.phones[name] = f"+91{uuid.uuid4().int % 10**10:010d}"
        with self.admin.begin() as conn:
            conn.execute(s.users.insert().values(
                id=self.users[name], org_id=self.org_id, full_name=name.title(), role=role,
                phone=self.phones[name], status="ACTIVE", secret_hash=SECRET_HASH,
                site_scope_ids=[uuid.UUID(x) for x in sites]))

    def token(self, who: str) -> str:
        if who not in self.tokens:
            r = self.client.post(f"{API}/auth/login",
                                 json={"phone": self.phones[who], "secret": SECRET})
            assert r.status_code == 200, r.text
            self.tokens[who] = r.json()["access_token"]
        return self.tokens[who]

    def call(self, method: str, path: str, body: Any = None, *, who: str = "owner",
             key: str | None = None, **kw: Any) -> Any:
        headers = {"Authorization": f"Bearer {self.token(who)}",
                   "Idempotency-Key": key or str(uuid.uuid4())}
        return self.client.request(method, API + path, json=body, headers=headers, **kw)

    def ok(self, method: str, path: str, body: Any = None, **kw: Any) -> Any:
        r = self.call(method, path, body, **kw)
        assert r.status_code < 300, f"{method} {path}: {r.status_code} {r.text}"
        return r.json()

    def fails(self, code: str, method: str, path: str, body: Any = None, **kw: Any) -> Any:
        r = self.call(method, path, body, **kw)
        assert r.status_code >= 400, f"{method} {path} unexpectedly worked: {r.text}"
        assert r.json()["error"]["code"] == code, r.text
        return r.json()["error"]

    def sql(self, statement: str, **params: Any) -> list[Any]:
        with self.admin.begin() as conn:
            result = conn.execute(sa.text(statement), params)
            return list(result.all()) if result.returns_rows else []

    # ---- shortcuts

    def site(self, name: str = "Site A", project: str | None = None, **kw: Any) -> str:
        project = project or self.ok("POST", "/projects", {"name": "P"})["id"]
        return self.ok("POST", "/sites", {"project_id": project, "name": name, "zone": "west",
                                          **kw})["id"]

    def cement(self, name: str = "Cement") -> str:
        return self.ok("POST", "/materials", {"name": name, "unit": "kg", "category": "CEMENT",
                                              "pack_size": "50", "pack_unit": "bag"})["id"]

    def vendor(self, name: str = "Shah Traders", **kw: Any) -> str:
        return self.ok("POST", "/vendors", {"name": name, "gstin": "27ABCDE1234F1Z5", **kw})["id"]

    def worker(self, name: str, site: str | None, *skills: str, rate: str = "800") -> str:
        return self.ok("POST", "/workers", {"name": name, "site_id": site, "zone": "west",
                                            "skills": list(skills), "daily_rate": rate})["id"]

    def task(self, site: str, name: str = "Slab", **kw: Any) -> str:
        body = {"site_id": site, "name": name, "planned_start": today().isoformat(),
                "duration_days": "2", **kw}
        return self.ok("POST", "/tasks", body)["id"]

    def opening(self, site: str, material: str, qty: str) -> None:
        """Verified stock, put there by a count that a second person approved."""
        if "checker" not in self.users:
            self.add_user("checker", "OWNER")
        count = self.ok("POST", "/stock-counts", {"site_id": site, "material_id": material,
                                                  "counted": qty, "unit": "kg"})
        self.ok("POST", f"/stock-counts/{count['id']}/approve", {}, who="checker")

    def stock(self, site: str, material: str) -> tuple[str, str, str]:
        found = self.ok("GET", f"/inventory/balances?site_id={site}&material_id={material}")
        row = found["items"][0]
        return tuple(str(row[k]).removesuffix(".000")  # type: ignore[return-value]
                     for k in ("book", "verified", "in_transit"))

    def healthy(self) -> None:
        result = self.ok("GET", "/health/invariants")
        assert result["ok"], result


@pytest.fixture
def client(admin: sa.Engine, _schema: None, tmp_path: Any) -> Any:
    redis.Redis.from_url(os.environ["TEST_REDIS_URL"]).flushdb()
    app = create_app(Settings.from_env(env(tmp_path)))
    with TestClient(app, base_url="https://api.example.com", follow_redirects=False,
                    raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def world(admin: sa.Engine, client: TestClient) -> World:
    return World(admin, client)


def days(n: int) -> str:
    return (today() + timedelta(days=n)).isoformat()
