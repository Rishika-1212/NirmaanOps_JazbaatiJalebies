"""Enrolment, login, sessions, Google login, realtime and the HTTP shell."""

import base64
import hashlib
import io
import json
import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
import redis
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from tests.integration.conftest import API, ORIGIN, SECRET, World, env

COOKIE = "nirmaan_refresh"


def login(world, who="owner", secret=SECRET, phone=None):
    return world.client.post(f"{API}/auth/login", json={"phone": phone or world.phones[who],
                                                        "secret": secret})


def refresh(world, **headers):
    return world.client.post(f"{API}/auth/refresh", headers=headers)


def bearer(response):
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def enrol(world, code, secret):
    return world.client.post(f"{API}/auth/enrol", json={"enrol_code": code, "secret": secret})


def invite(world, site, phone="+919800000002", **kw):
    return world.call("POST", "/users", {"full_name": "Raju", "phone": phone, "role": "SUPERVISOR",
                                         "site_scope_ids": [site]}, **kw)


@pytest.fixture
def phone():
    return f"+91{uuid.uuid4().int % 10**10:010d}"


def test_login_sets_a_safe_cookie_and_keeps_the_token_out_of_it(world):
    r = login(world)
    cookie = r.headers["set-cookie"]
    for part in ("HttpOnly", "Secure", "SameSite=strict", f"Path={API}/auth"):
        assert part in cookie
    assert "refresh" not in r.text and r.headers["cache-control"] == "no-store"
    me = world.client.get(f"{API}/me", headers=bearer(r)).json()
    assert me["org_wide"] and me["can_view_financials"]


def test_every_failed_login_looks_the_same(world, phone):
    def shape(r):
        assert r.status_code == 401
        return {k: v for k, v in r.json()["error"].items() if k != "request_id"}

    first = shape(login(world, secret="nope"))
    assert shape(login(world, phone=phone)) == first
    for _ in range(4):
        login(world, secret="nope")
    assert shape(login(world)) == first  # locked, even with the right secret
    world.sql("update users set locked_until = now() - interval '1 second'")
    assert login(world).status_code == 200


def test_enrolment(world, phone):
    site = world.site()
    made = invite(world, site, phone, key="invite-key-1")
    again = invite(world, site, phone, key="invite-key-1")
    assert again.json() == made.json() and again.headers["Idempotent-Replayed"] == "true"
    code = made.json()["enrolment"]["qr_payload"]
    assert code not in str(world.sql("select response_json from idempotency_keys"))
    for weak in ("123456", "000000", "shortpass", "aaaaaaaaaaaa", phone.lstrip("+") + "!!"):
        r = enrol(world, code, weak)
        assert r.status_code == 422 and weak not in r.text
    done = enrol(world, code, "SitePass#2026")
    assert done.status_code == 201 and done.json()["user"]["can_view_financials"] is False
    assert enrol(world, code, "SitePass#2026").status_code == 401
    assert login(world, phone=phone, secret="SitePass#2026").status_code == 200
    length = world.sql("select max(s.expires_at - s.created_at) from auth_sessions s join users u "
                       "on u.id = s.user_id where u.phone = :p", p=phone)[0][0]
    assert length == timedelta(days=30)
    assert invite(world, site, phone).status_code == 409


def test_new_invite_replaces_the_old_code(world, phone):
    site = world.site()
    first = invite(world, site, phone).json()["enrolment"]["qr_payload"]
    second = invite(world, site, phone)
    code = second.json()["enrolment"]["qr_payload"]
    assert second.status_code == 200
    for bad in (first, code[:-3] + "zzz", "junk"):
        assert enrol(world, bad, "SitePass#2026").status_code == 401
    world.sql("update enrolments set expires_at = now()")
    assert enrol(world, code, "SitePass#2026").status_code == 401


def test_forgotten_pin_reset_logs_out_everywhere(world, phone):
    code = invite(world, world.site(), phone).json()["enrolment"]["qr_payload"]
    old = enrol(world, code, "SitePass#2026")
    user = old.json()["user"]["id"]
    new = world.ok("POST", f"/users/{user}/enrolment")["enrolment"]["qr_payload"]
    assert world.client.get(f"{API}/me", headers=bearer(old)).status_code == 401
    assert login(world, phone=phone, secret="SitePass#2026").status_code == 401
    assert enrol(world, new, "NewSitePass#26").status_code == 201
    world.fails("CANNOT_RESET_SELF", "POST", f"/users/{world.users['owner']}/enrolment")


def test_user_scope_rules(world, admin, phone):
    theirs = World(admin, world.client).site()
    for site in (theirs, str(uuid.uuid4())):
        assert invite(world, site, phone).status_code == 404
    world.fails("VALIDATION_ERROR", "POST", "/users", {"full_name": "A", "phone": phone,
                                                       "role": "SUPERVISOR"})


def test_refresh_rotates_and_reuse_ends_the_session(world):
    login(world)
    old = world.client.cookies.get(COOKIE)
    ends = "select max(expires_at) from auth_sessions where org_id = :o"
    before = world.sql(ends, o=world.org_id)
    fresh = refresh(world, Origin=ORIGIN)
    new = world.client.cookies.get(COOKIE)
    assert fresh.status_code == 200 and new != old
    assert world.sql(ends, o=world.org_id) == before  # refreshing does not extend the session
    assert refresh(world, Origin="https://evil.example").status_code == 403
    for token in (old, new):
        world.client.cookies.clear()
        assert refresh(world, Cookie=f"{COOKIE}={token}").status_code == 401
    assert world.client.get(f"{API}/me", headers=bearer(fresh)).status_code == 401


def test_logout_and_expiry(world):
    r = login(world)
    assert world.client.post(f"{API}/auth/logout").status_code == 204
    assert world.client.get(f"{API}/me", headers=bearer(r)).status_code == 401
    assert world.client.post(f"{API}/auth/logout").status_code == 204
    r = login(world)
    world.client.app.state.auth_service._now = lambda: datetime.now(UTC) + timedelta(minutes=16)
    assert world.client.get(f"{API}/me", headers=bearer(r)).status_code == 401


def test_settings_validation(world):
    path = "/settings/assumptions"
    assert world.ok("PATCH", path, {"ot_multiplier": "1.5"})["ot_multiplier"] == "1.5"
    for bad in ({"ot_multiplier": 1.5}, {"ot_multiplier": "2.5"}, {"ot_multiplier": None},
                {"ot_multiplier": "NaN"}, {"payroll_day": 9}, {"wastage_min_pct": "20"}, {},
                {"x": 1}):
        world.fails("VALIDATION_ERROR", "PATCH", path, bad)
    world.ok("PATCH", path, {"payroll_cycle": "MONTHLY", "payroll_day": 28})
    world.fails("VALIDATION_ERROR", "PATCH", path, {"payroll_cycle": "WEEKLY"})
    world.ok("PATCH", "/preferences", {"language": "mr"})
    assert world.ok("GET", "/preferences")["language"] == "mr"


def test_error_envelope_cors_and_request_id(world):
    r = world.client.get(f"{API}/nope", headers={"Origin": ORIGIN, "X-Request-ID": "9876543210"})
    error = r.json()["error"]
    assert set(error) == {"code", "message", "speak_key", "details", "request_id"}
    assert r.headers["x-request-id"] == error["request_id"] != "9876543210"
    assert r.headers["access-control-allow-origin"] == ORIGIN
    other = world.client.get(f"{API}/nope", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in other.headers
    assert world.client.get("/readyz").json()["status"] == "ready"
    r = world.client.post(f"{API}/auth/login", json={"phone": "98765", "secret": "s3cr3t", "z": 1})
    assert r.status_code == 422 and "98765" not in r.text and "s3cr3t" not in r.text
    r = world.client.patch(f"{API}/preferences", json={"language": "hi"}, headers=bearer(
        login(world)))
    assert r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_logs_hold_no_personal_data(world):
    out = io.StringIO()
    logging.getLogger().handlers[0].setStream(out)
    login(world, secret="topsecretpw")
    logging.getLogger("nirmaanops").info("call +91 98000 00001", extra={"wage": "900.55",
                                                                       "transcript": "bhai"})
    world.client.app.state.auth_service.login = None  # force an unexpected crash
    r = login(world)
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"
    text = out.getvalue()
    assert '"error_type"' in text and '"route"' in text
    for secret in (world.phones["owner"][3:], "98000 00001", "topsecretpw", "900.55", "bhai"):
        assert secret not in text


def test_startup_refuses_unsafe_settings(client, tmp_path):
    base = env(tmp_path)
    prod = {**base, "ENVIRONMENT": "production", "STORAGE_BACKEND": "local"}
    for bad in ({"CORS_ALLOWED_ORIGINS": "*"}, {"CORS_ALLOWED_ORIGINS": "http://a.example"},
                {"JWT_SECRET": "short"}, {"COOKIE_SECURE": "false"}, {"GOOGLE_CLIENT_ID": "x"},
                {"STORAGE_BACKEND": "r2"}):
        with pytest.raises((RuntimeError, ValueError)):
            Settings.from_env({**prod, **bad})
    import os

    unsafe = {**prod, "DATABASE_URL": os.environ["TEST_ADMIN_DATABASE_URL"]}
    with pytest.raises(RuntimeError, match="row-level"), TestClient(
        create_app(Settings.from_env(unsafe))):
        pass
    with TestClient(create_app(Settings.from_env(prod))) as live:
        assert live.get("/docs").status_code == 404
        sim = live.post(f"{API}/webhooks/whatsapp/simulate", json={"phone": "+919800000001",
                                                                  "text": "hi"})
        assert sim.status_code == 404


def test_login_rate_limit(client, tmp_path):
    app = create_app(Settings.from_env(env(tmp_path, AUTH_RATE_LIMIT_PER_MINUTE="3")))
    with TestClient(app) as c:
        replies = [c.post(f"{API}/auth/login", json={}) for _ in range(9)]
    limited = [r for r in replies if r.status_code == 429]
    assert limited and int(limited[0].headers["retry-after"]) <= 60


def test_google_login(world, tmp_path):
    assert world.client.get(f"{API}/auth/providers").json() == {"google_oauth_enabled": False}
    assert world.client.get(f"{API}/auth/google/start").status_code == 404
    world.sql("update users set email = 'o@x.example' where id = :i", i=world.users["owner"])
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    now, sent = {}, {}

    def google(request):
        if "token" not in request.url.path:
            return httpx.Response(200, json={"keys": [{**public, "kid": "k1", "alg": "RS256"}]})
        verifier = parse_qs(request.content.decode())["code_verifier"][0]
        digest = hashlib.sha256(verifier.encode()).digest()
        assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == sent["code_challenge"]
        t = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": "cid", "sub": str(world.org_id),
                  "email": "O@x.example", "email_verified": True, "nonce": sent["nonce"],
                  "iat": t, "exp": t + 600, **now}
        return httpx.Response(200, json={"id_token": jwt.encode(claims, key, "RS256",
                                                               {"kid": "k1"})})

    settings = Settings.from_env(env(
        tmp_path, GOOGLE_CLIENT_ID="cid", GOOGLE_CLIENT_SECRET="sec",
        GOOGLE_REDIRECT_URI="https://api.example.com/cb"))
    with TestClient(create_app(settings), base_url="https://api.example.com",
                    follow_redirects=False) as c:
        c.app.state.auth_service._http = httpx.AsyncClient(transport=httpx.MockTransport(google))

        def go(state=None, **claims):
            now.clear()
            now.update(claims)
            start = c.get(f"{API}/auth/google/start").headers["location"]
            sent.update({k: v[0] for k, v in parse_qs(urlsplit(start).query).items()})
            return c.get(f"{API}/auth/google/callback", params={
                "code": "z", "state": state or sent["state"]}).headers["location"]

        assert go() == f"{ORIGIN}/auth/callback"
        assert c.post(f"{API}/auth/refresh").status_code == 200
        for bad in ({"state": "x"}, {"nonce": "x"}, {"aud": "x"}, {"email_verified": False}):
            assert go(**bad).endswith("error=GOOGLE_LOGIN_FAILED"), bad
        assert go(sub="someone-else").endswith("error=GOOGLE_NOT_LINKED")


def test_realtime_sends_ids_and_respects_scope(world):
    import os

    bus = redis.Redis.from_url(os.environ["TEST_REDIS_URL"])
    site, hidden = world.site(), world.site("Hidden")
    world.add_user("boss", "SUPERVISOR", site)

    def announce(resource, where, **extra):
        bus.publish(f"rt:{world.org_id}", json.dumps({
            "event_type": "x", "resource_type": resource, "resource_id": str(uuid.uuid4()),
            "site_id": where, **extra}))

    with world.client.websocket_connect(f"{API}/ws") as ws:
        ws.send_json({"type": "auth", "access_token": world.token("boss")})
        assert ws.receive_json() == {"type": "ready"}
        announce("bill", site)
        announce("receipt", None)
        announce("receipt", hidden)
        announce("pending_action", site)
        bus.publish(f"rt:{world.org_id}", "junk")
        announce("receipt", site, rate="55")
        event = ws.receive_json()
        assert (event["resource_type"], event["site_id"]) == ("receipt", site)
        assert "rate" not in event
    with world.client.websocket_connect(f"{API}/ws") as ws:
        ws.send_json({"type": "auth", "access_token": "bad"})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 4401
    with pytest.raises(WebSocketDisconnect), world.client.websocket_connect(
        f"{API}/ws", headers={"origin": "https://evil.example"}):
        pass
