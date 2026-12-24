"""Meta WhatsApp Cloud API: signature check, inbound parsing and sending."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

import httpx

from app.application.ports import WhatsAppMessage

GRAPH_URL = "https://graph.facebook.com/v21.0"


def signature_ok(app_secret: str, raw_body: bytes, header: str | None) -> bool:
    """Checked against the exact bytes received; re-encoded JSON would not match."""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header[7:].encode())


def parse_inbound(body: Any) -> list[WhatsAppMessage]:
    """Text and button replies. Anything else, including delivery receipts, is skipped."""
    found = []
    try:
        changes = [c["value"] for e in body["entry"] for c in e["changes"]]
    except (KeyError, TypeError):
        return []
    for value in changes:
        for m in value.get("messages", []) if isinstance(value, dict) else []:
            try:
                if m["type"] == "text":
                    text = m["text"]["body"]
                elif m["type"] == "button":
                    text = m["button"]["text"]
                elif m["type"] == "interactive":
                    text = m["interactive"]["button_reply"]["title"]
                else:
                    continue
                found.append(WhatsAppMessage(
                    str(m["id"]), "+" + str(m["from"]).lstrip("+"), str(text)[:4000]))
            except (KeyError, TypeError):
                continue
    return found


class CloudGateway:
    def __init__(self, verify_token: str | None, app_secret: str | None, *,
                 simulator: bool) -> None:
        self._verify_token = verify_token
        self._app_secret = app_secret
        self._simulator = simulator

    @property
    def simulator_enabled(self) -> bool:
        return self._simulator

    def verify_token_ok(self, token: str) -> bool:
        return self._verify_token is not None and hmac.compare_digest(
            self._verify_token.encode(), token.encode())

    def signature_ok(self, raw_body: bytes, header: str | None) -> bool:
        return self._app_secret is not None and signature_ok(self._app_secret, raw_body, header)

    def parse(self, body: Any) -> list[WhatsAppMessage]:
        return parse_inbound(body)


class CloudSender:
    def __init__(self, http: httpx.AsyncClient, phone_number_id: str | None,
                 token: str | None) -> None:
        self._http = http
        self._id = phone_number_id
        self._token = token

    async def send_text(self, phone: str, text: str) -> str | None:
        """Return Meta's message id, or ``None`` when WhatsApp is not set up."""
        if not self._id or not self._token:
            return None
        response = await self._http.post(
            f"{GRAPH_URL}/{self._id}/messages",
            headers={"Authorization": f"Bearer {self._token}"},
            json={"messaging_product": "whatsapp", "to": phone.lstrip("+"), "type": "text",
                  "text": {"body": text}})
        response.raise_for_status()
        return str(response.json()["messages"][0]["id"])
