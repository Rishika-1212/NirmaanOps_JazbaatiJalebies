"""A browser recording, from upload to a confirmed or rejected entry, over the real API."""

import dataclasses
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.infrastructure.ai.adapter import VoiceAIAdapter
from app.infrastructure.ai.ports import ExtractionKind, ExtractionResult
from app.infrastructure.ai.replay_provider import write_fixture
from app.infrastructure.ai.schemas import TurnCandidate
from app.main import create_app
from tests.integration.conftest import World, env

# The header every browser WebM recording starts with. It carries no duration.
WEBM = bytes.fromhex("1a45dfa39f4286810142f7810142f2810442f381084282847765626d42878104428581021853806701ffffffffffffff")


def heard(transcript, clear=True):
    return {"transcript": transcript, "speech_clear": clear, "intent": "RECORD", "parts": []}


@pytest.fixture
def voice(admin, _schema, tmp_path, monkeypatch):
    replay = tmp_path / "replay"
    replay.mkdir()
    for name, value in {"AI_MODE": "replay", "APP_ENV": "test", "REPLAY_DIR": str(replay)}.items():
        monkeypatch.setenv(name, value)
    app = create_app(Settings.from_env(env(tmp_path, AI_MODE="replay")))
    with TestClient(app, base_url="https://api.example.com", follow_redirects=False,
                    raise_server_exceptions=False) as client:
        world = World(admin, client)
        world.replay = replay
        world.site_id, world.cement_id = world.site("Baner Tower"), world.cement()
        yield world


def record(world, transcript=None, clear=True, who="owner"):
    """Upload a unique recording the way the browser does, and return its media id."""
    audio = WEBM + uuid.uuid4().bytes
    if transcript is not None:
        write_fixture(world.replay, name="clip", kind=ExtractionKind.TURN, data=audio,
                      candidate_json=json.dumps(heard(transcript, clear)))
    made = world.ok("POST", "/media/uploads",
                    {"kind": "AUDIO", "mime": "audio/webm", "size": len(audio)}, who=who)
    put = world.client.put(made["upload_url"], content=audio, headers=made["headers"])
    assert put.status_code == 204, put.text
    assert world.ok("POST", f"/media/{made['media_id']}/complete", who=who)["status"] == "READY"
    return made["media_id"]


def talk(world, who="owner"):
    return f"/conversations/{world.ok('POST', '/conversations', {'channel': 'voice'}, who=who)['id']}/turns"


def said(world, transcript):
    return world.ok("POST", talk(world),
                    {"media_id": record(world, transcript), "duration_ms": 2500})


def rows(world, table):
    return world.sql(f"select count(*) from {table} where org_id=:o", o=world.org_id)[0][0]


def test_recording_to_confirmed_receipt_once(voice):
    turn = said(voice, "100 bori cement aayi")
    draft = turn["pending_action"]
    assert turn["user_turn"]["text"] == "100 bori cement aayi"
    assert turn["turn"]["text"] == "Received 100 bag of Cement at Baner Tower. Save this?"
    assert (turn["ai_mode"], draft["command"], draft["status"]) == ("replay", "receipt.create", "PENDING")
    assert rows(voice, "stock_ledger") == rows(voice, "receipts") == 0

    confirm = f"/pending-actions/{draft['id']}/confirm"
    first, again = (voice.call("POST", confirm, key=f"voice-confirm-{draft['id']}") for _ in "ab")
    assert (first.status_code, again.status_code) == (201, 201) and first.json() == again.json()
    voice.fails("ACTION_ALREADY_HANDLED", "POST", confirm)
    assert rows(voice, "stock_ledger") == rows(voice, "receipts") == 1
    assert voice.stock(voice.site_id, voice.cement_id)[0] == "5000"
    audit = voice.sql("select trigger_src, actor_id from change_events where org_id=:o "
                      "and entity_type='receipt' and pending_action_id=:p",
                      o=voice.org_id, p=draft["id"])
    assert [tuple(a) for a in audit] == [("voice", voice.users["owner"])]
    noted = voice.sql("select after_json from change_events where org_id=:o "
                      "and command='conversation.save_turn' and entity_type='conversation'",
                      o=voice.org_id)
    assert noted[0][0] == {"has_draft": True, "ai_mode": "replay"}
    voice.healthy()


def test_simultaneous_confirmations_write_once(voice):
    confirm = f"/pending-actions/{said(voice, '7 bori cement aayi')['pending_action']['id']}/confirm"
    voice.token("owner")
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(lambda _: voice.call("POST", confirm).status_code, range(4)))
    assert codes == [201, 409, 409, 409]
    assert rows(voice, "stock_ledger") == rows(voice, "receipts") == 1


def test_rejected_and_expired_entries_write_nothing(voice):
    rejected = said(voice, "10 bori cement aayi")["pending_action"]["id"]
    assert voice.ok("POST", f"/pending-actions/{rejected}/cancel")["status"] == "CANCELLED"
    voice.fails("ACTION_ALREADY_HANDLED", "POST", f"/pending-actions/{rejected}/confirm")
    expired = said(voice, "20 bori cement aayi")["pending_action"]["id"]
    voice.sql("update pending_actions set expires_at=now()-interval '1 second' where id=:i", i=expired)
    voice.fails("ACTION_EXPIRED", "POST", f"/pending-actions/{expired}/confirm")
    assert rows(voice, "stock_ledger") == rows(voice, "receipts") == 0


def test_recordings_that_cannot_be_trusted_make_no_draft(voice):
    path = talk(voice)
    unclear = record(voice, "100 bori cement aayi", clear=False)
    voice.fails("VOICE_UNCLEAR", "POST", path, {"media_id": unclear, "duration_ms": 2500})
    voice.fails("VOICE_EMPTY", "POST", path, {"media_id": record(voice, " "), "duration_ms": 2500})
    clear = record(voice, "100 bori cement aayi")
    voice.fails("VOICE_REJECTED", "POST", path, {"media_id": clear})
    voice.fails("VOICE_REJECTED", "POST", path, {"media_id": clear, "duration_ms": 30_001})
    voice.fails("VOICE_NOT_SIMULATED", "POST", path, {"media_id": record(voice), "duration_ms": 2500})
    assert rows(voice, "pending_actions") == rows(voice, "conversation_turns") == 0


def test_retry_keeps_its_answer_even_if_the_model_changes_its_mind(voice):
    class Fickle:
        calls = 0

        async def extract(self, request):
            if request.media:
                self.calls += 1
            return ExtractionResult(
                candidate=TurnCandidate.model_validate(heard(f"{self.calls}0 bori cement aayi")),
                provider="gemini", model_id="m", prompt_version="p", input_sha256="0", latency_ms=0,
                attempts=1)

    model, app = Fickle(), voice.client.app.state.application
    app.services = dataclasses.replace(app.services, ai=VoiceAIAdapter(model, mode="live"))
    path, body = talk(voice), {"media_id": record(voice), "duration_ms": 2500}
    first, again = (voice.call("POST", path, body, key="same-recording") for _ in "ab")
    assert first.json() == again.json() and first.json()["ai_mode"] == "live"
    assert again.headers["Idempotent-Replayed"] == "true"
    assert model.calls == rows(voice, "pending_actions") == 1
    other = {"media_id": record(voice), "duration_ms": 2500}
    assert voice.call("POST", path, other, key="same-recording").json()["error"]["code"] == (
        "IDEMPOTENCY_CONFLICT")
    assert model.calls == 1


def test_another_organisation_cannot_reach_any_step(voice, admin):
    other = World(admin, voice.client)
    media, path = record(voice, "100 bori cement aayi"), talk(voice)
    draft = said(voice, "100 bori cement aayi")["pending_action"]["id"]
    body = {"media_id": media, "duration_ms": 2500}
    other.fails("NOT_FOUND", "POST", f"/media/{media}/complete")
    other.fails("NOT_FOUND", "POST", path, body)
    other.fails("NOT_FOUND", "POST", talk(other), body)
    for step in ("confirm", "cancel"):
        other.fails("NOT_FOUND", "POST", f"/pending-actions/{draft}/{step}")
    assert rows(voice, "stock_ledger") == rows(other, "stock_ledger") == 0
    assert voice.ok("GET", f"/pending-actions/{draft}")["status"] == "PENDING"
