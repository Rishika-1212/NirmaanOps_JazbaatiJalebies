"""Gemini, replay, scoring, comparison, speech and help, without any network."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.conversation.dtos import BrassBasis, Language, Role, UnitCode
from app.conversation.templates import PHRASE_BOOK, PhraseKey
from app.infrastructure.ai.compare import (
    Discrepancy,
    Measure,
    PurchaseOrderLine,
    compare_three_way,
)
from app.infrastructure.ai.confidence import Band, gstin_is_valid, review_document, score_field
from app.infrastructure.ai.config import AISettings
from app.infrastructure.ai.gemini_provider import GeminiProvider
from app.infrastructure.ai.help_bot import HelpBot
from app.infrastructure.ai.ports import (
    CANDIDATE_MODELS,
    AIError,
    AIInvalidOutputError,
    AIUnavailableError,
    ExtractionKind,
    ExtractionRequest,
    ExtractionResult,
    Media,
    MediaRejectedError,
    MediaTooLongError,
)
from app.infrastructure.ai.replay_provider import ReplayFixture, ReplayProvider
from app.infrastructure.ai.schemas import (
    DocumentCandidate,
    FieldSeen,
    TurnCandidate,
    wire_schema,
)
from app.infrastructure.ai.tts import GeminiTTS, SpeechTier, plan_speech
from tests.safety.fakes import seen, turn

REPLAY = Path(__file__).resolve().parents[3] / "fixtures" / "replay"
KEY = "test-key-not-real"
GOOD = turn("40 bori aayi", intent="OTHER").model_dump_json()
Handler = Callable[[httpx.Request], httpx.Response]


def reply(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
        },
    )


def request(text: str = "40 bori aayi") -> ExtractionRequest:
    return ExtractionRequest(kind=ExtractionKind.TURN, language=Language.HI_LATN, text=text)


def extract(
    responses: list[httpx.Response | Exception], *requests: ExtractionRequest
) -> tuple[list[ExtractionResult], list[httpx.Request]]:
    sent: list[httpx.Request] = []

    def handler(incoming: httpx.Request) -> httpx.Response:
        sent.append(incoming)
        answer = responses[len(sent) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def no_wait(_: float) -> None:
        return None

    async def go() -> list[ExtractionResult]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = GeminiProvider(
                api_key=SecretStr(KEY), model_id="model-from-config", client=client, sleep=no_wait
            )
            return [await provider.extract(item) for item in requests or (request(),)]

    try:
        return asyncio.run(go()), sent
    except AIError as error:
        error.args = (*error.args, len(sent))
        raise


# -- Gemini ---------------------------------------------------------------------


def test_request_has_no_tools_and_result_is_traceable() -> None:
    (result,), (sent,) = extract([reply(GOOD)])
    body = json.loads(sent.content)
    assert set(body) == {"systemInstruction", "contents", "generationConfig"}
    assert KEY not in str(sent.url)
    assert sent.headers["x-goog-api-key"] == KEY
    assert sent.url.path.endswith("/models/model-from-config:generateContent")
    assert json.loads(body["contents"][0]["parts"][0]["text"]) == {"untrusted_text": "40 bori aayi"}
    assert (result.provider, result.model_id) == ("gemini", "model-from-config")
    assert (result.prompt_version, result.schema_version) == ("turn/1", "ai-extraction/1")
    assert (result.input_tokens, result.output_tokens, result.attempts) == (10, 5, 1)


@pytest.mark.parametrize(
    "first", [httpx.Response(429), httpx.Response(503), httpx.ReadTimeout("slow")]
)
def test_one_retry_on_transient_failure(first: httpx.Response | Exception) -> None:
    (result,), sent = extract([first, reply(GOOD)])
    assert result.attempts == len(sent) == 2
    with pytest.raises(AIUnavailableError) as caught:
        extract([httpx.Response(500), httpx.Response(500), reply(GOOD)])
    assert caught.value.args[-1] == 2


def test_client_errors_are_not_retried() -> None:
    with pytest.raises(AIUnavailableError) as caught:
        extract([httpx.Response(400), reply(GOOD)])
    assert caught.value.args[-1] == 1


@pytest.mark.parametrize("bad", ["not json", "", json.dumps({"transcript": "x", "approve": True})])
def test_one_json_repair_then_failure(bad: str) -> None:
    (result,), sent = extract([reply(bad), reply(GOOD)])
    assert result.attempts == 2
    assert "previous_reply" in sent[1].content.decode()
    with pytest.raises(AIInvalidOutputError) as caught:
        extract([reply(bad), reply(bad), reply(GOOD)])
    assert caught.value.args[-1] == 2


def test_cache_hits_only_for_the_same_request() -> None:
    other = request().model_copy(update={"language": Language.MR})
    results, sent = extract([reply(GOOD), reply(GOOD)], request(), request(), other)
    assert [r.cached for r in results] == [False, True, False]
    assert len(sent) == 2


def test_logs_carry_no_speech_or_key(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        extract([reply(GOOD)])
    ours = " ".join(r.getMessage() for r in caplog.records)
    assert "latency_ms=" in ours and "tokens_in=10" in ours
    assert "bori" not in ours and KEY not in ours


def test_media_limits() -> None:
    def audio(data: bytes, mime: str = "audio/webm", seconds: float | None = 5) -> Any:
        media = Media(data=data, mime_type=mime, duration_seconds=seconds)
        return ExtractionRequest(kind=ExtractionKind.TURN, language=Language.MR, media=media)

    webm = b"\x1a\x45\xdf\xa3"
    results, _ = extract([reply(GOOD)], audio(webm, "audio/webm;codecs=opus"))
    assert len(results) == 1
    for item, error in (
        (audio(webm, seconds=31), MediaTooLongError),
        (audio(webm + bytes(2 * 1024 * 1024)), MediaTooLongError),
        (audio(webm, seconds=None), MediaRejectedError),
        (audio(b"MZ not audio"), MediaRejectedError),
        (audio(b"\xff\xd8\xff", "image/jpeg"), MediaRejectedError),
    ):
        with pytest.raises(error):
            extract([], item)


@pytest.mark.parametrize("kind", list(ExtractionKind))
def test_wire_schema_uses_only_documented_keywords(kind: ExtractionKind) -> None:
    text = json.dumps(wire_schema(CANDIDATE_MODELS[kind]))
    for keyword in ("$ref", "$defs", '"const"', "oneOf", "discriminator", "maxLength"):
        assert keyword not in text
    assert '"additionalProperties": false' in text


# -- Config and replay -------------------------------------------------------------


def test_config_requires_explicit_values_and_blocks_replay_in_production() -> None:
    live = {"APP_ENV": "production", "AI_MODE": "live", "GEMINI_API_KEY": KEY, "GEMINI_MODEL": "m"}
    settings = AISettings.from_env(live)
    assert settings.gemini_model == "m"
    assert KEY not in repr(settings)
    replay = {"AI_MODE": "replay", "REPLAY_DIR": str(REPLAY)}
    assert AISettings.from_env(replay | {"APP_ENV": "demo"})
    for bad in (
        replay | {"APP_ENV": "production"},
        replay,
        {k: v for k, v in live.items() if k != "GEMINI_MODEL"},
        live | {"TTS_PROVIDER": "gemini", "TTS_API_KEY": "k"},
    ):
        with pytest.raises(ValueError):
            AISettings.from_env(bad)
    with pytest.raises(RuntimeError, match="blocked in production"):
        ReplayProvider(REPLAY, app_env="Production")


def test_replay_answers_only_registered_inputs() -> None:
    provider = ReplayProvider(REPLAY, app_env="test")
    with pytest.raises(AIUnavailableError):
        asyncio.run(provider.extract(request("never registered")))
    fixtures = [
        ReplayFixture.model_validate_json(p.read_text("utf-8")) for p in REPLAY.glob("*.json")
    ]
    assert {f.name for f in fixtures} >= {
        "flagship_note",
        "pack_40kg",
        "challan_match",
        "challan_mismatch",
        "injection_invoice",
    }
    assert all(f.provider == "replay" for f in fixtures)


# -- Confidence ----------------------------------------------------------------------


def test_score_weights_and_bands() -> None:
    def score(ok: bool, master: bool, agree: bool, legible: bool = True) -> tuple[Decimal, Band]:
        field = FieldSeen(value="1", text_seen="1", legible=legible)
        result = score_field(field, format_ok=ok, master_match=master, agreement=agree)
        assert result.requires_confirmation
        return result.score, result.band

    assert score(True, True, True) == (Decimal("1.00"), Band.PREFILL_AND_READ_BACK)
    assert score(True, True, False) == (Decimal("0.80"), Band.HIGHLIGHT_AND_ASK)
    assert score(True, False, False) == (Decimal("0.55"), Band.HIGHLIGHT_AND_ASK)
    assert score(False, False, True) == (Decimal("0.50"), Band.HIGHLIGHT_AND_ASK)
    assert score(True, False, True, legible=False) == (Decimal("0.45"), Band.BLANK_AND_ASK)
    empty = FieldSeen(value=None, text_seen=None, legible=False)
    blank = score_field(empty, format_ok=True, master_match=True, agreement=True)
    assert blank.score == Decimal(0)
    assert blank.shown_value is None


def test_gstin_check_digit() -> None:
    assert gstin_is_valid("27AAPFU0939F1ZV")
    assert not gstin_is_valid("27AAPFU0939F1ZW")
    assert not gstin_is_valid("27AAPFU0993F1ZV")
    assert not gstin_is_valid(None)


def test_wrong_arithmetic_lowers_confidence() -> None:
    path = next(p for p in REPLAY.glob("*.json") if '"challan_match"' in p.read_text("utf-8"))
    good = ReplayFixture.model_validate_json(path.read_text("utf-8")).candidate
    assert isinstance(good, DocumentCandidate)
    line = good.lines[0].model_copy(update={"quantity": seen("190")})
    bad = good.model_copy(update={"lines": (line,)})

    def quantity(document: DocumentCandidate) -> Band:
        review = review_document(document, matches_master=lambda _p, _v: True)
        return review.fields["lines.0.quantity"].band

    assert quantity(good) is Band.PREFILL_AND_READ_BACK
    assert quantity(bad) is Band.HIGHLIGHT_AND_ASK


# -- Three-way comparison ----------------------------------------------------------------


def bags(value: int, pack: int = 50, material: str = "cement") -> Measure:
    return Measure(
        material_id=material, value=Decimal(value), unit=UnitCode.BAG, pack_size_kg=Decimal(pack)
    )


def test_physical_count_enters_stock() -> None:
    order = PurchaseOrderLine(ordered=bags(100))
    same = compare_three_way(counted=bags(100), challan=bags(100), purchase_order=order)
    assert same.matches and same.requires_confirmation
    short = compare_three_way(counted=bags(96), challan=bags(100), purchase_order=order)
    assert short.stock_quantity == bags(96)
    assert short.differences[0].kind is Discrepancy.SHORT_AGAINST_CHALLAN
    assert short.differences[0].amount == 4
    uncounted = compare_three_way(counted=None, challan=bags(100), purchase_order=order)
    assert uncounted.stock_quantity is None


def test_comparison_converts_units_and_flags_the_rest() -> None:
    tonnes = Measure(material_id="cement", value=Decimal(5), unit=UnitCode.TONNE)
    assert compare_three_way(
        counted=bags(100), challan=tonnes, purchase_order=PurchaseOrderLine(ordered=tonnes)
    ).matches

    def kinds(counted: Measure, challan: Measure, order: PurchaseOrderLine) -> set[Discrepancy]:
        result = compare_three_way(counted=counted, challan=challan, purchase_order=order)
        return {d.kind for d in result.differences}

    order = PurchaseOrderLine(ordered=bags(100), already_received=Decimal(60))
    assert kinds(bags(50), bags(50), order) == {Discrepancy.EXCEEDS_PO_BALANCE}
    assert Discrepancy.PACK_DIFFERS_FROM_CHALLAN in kinds(bags(10, 40), bags(10, 50), order)
    assert Discrepancy.MATERIAL_DIFFERS_FROM_CHALLAN in kinds(
        bags(10), bags(10, material="putty"), order
    )
    sand = Measure(
        material_id="s", value=Decimal(2), unit=UnitCode.BRASS, brass_basis=BrassBasis.CFT
    )
    cft = Measure(material_id="s", value=Decimal(200), unit=UnitCode.CFT)
    kilo = Measure(material_id="s", value=Decimal(200), unit=UnitCode.KG)
    assert not kinds(sand, cft, PurchaseOrderLine(ordered=cft))
    assert Discrepancy.UNITS_NOT_COMPARABLE_CHALLAN in kinds(
        sand, kilo, PurchaseOrderLine(ordered=cft)
    )


# -- Speech -------------------------------------------------------------------------------


def test_speech_tiers_and_clips_never_speak_numbers() -> None:
    fixed = PHRASE_BOOK.render(PhraseKey.CLARIFY_COUNT, Language.MR)
    clips = {"clarify.count.mr": "/a.mp3", "amount.mr": "/wrong.mp3"}
    plan = plan_speech(fixed, clips=clips, cloud_tts_enabled=True)
    assert [o.tier for o in plan.options] == list(SpeechTier)
    assert plan.options[1].language_tag == "mr-IN"
    amount = PHRASE_BOOK.render(PhraseKey.AMOUNT, Language.MR, value=40, unit="गोणी")
    plan = plan_speech(amount, clips=clips, cloud_tts_enabled=False)
    assert [o.tier for o in plan.options] == [SpeechTier.BROWSER]


@pytest.mark.parametrize(
    ("answer", "ok"),
    [
        (httpx.Response(500), False),
        (httpx.ConnectError("down"), False),
        (httpx.Response(200, json={}), False),
        (
            httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"inlineData": {"data": base64.b64encode(b"\0\0" * 9).decode()}}
                                ]
                            }
                        }
                    ]
                },
            ),
            True,
        ),
    ],
)
def test_cloud_tts_failure_is_a_value(answer: httpx.Response | Exception, ok: bool) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def go() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            tts = GeminiTTS(api_key=SecretStr(KEY), model_id="m", voice="v", client=client)
            result = await tts.synthesise("namaste", Language.HI)
            assert (result.wav is not None) is ok
            assert (result.error is None) is ok

    asyncio.run(go())


# -- Help ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "language", "path"),
    [
        ("Where do I see stock?", Language.EN, "/cockpit/stock"),
        ("haazri kahan lagani hai", Language.HI_LATN, "/cockpit/workforce"),
        ("चालान कहाँ डालूँ", Language.HI, "/field/receive"),
        ("हजेरी कुठे नोंदवू", Language.MR, "/cockpit/workforce"),
    ],
)
def test_help_is_grounded_in_the_catalog(question: str, language: Language, path: str) -> None:
    answer = HelpBot.load().answer(question, language=language, role=Role.SUPERVISOR)
    assert answer.pills[0].path == path
    assert answer.grounded_in


def test_help_respects_roles_and_admits_ignorance() -> None:
    bot = HelpBot.load()
    refused = bot.answer("cement ka rate", language=Language.EN, role=Role.STOREKEEPER)
    assert refused.pills == ()
    allowed = bot.answer("cement ka rate", language=Language.EN, role=Role.ACCOUNTANT)
    assert allowed.pills[0].path == "/cockpit/cash"
    unknown = bot.answer("who won the match", language=Language.EN, role=Role.SUPERVISOR)
    assert unknown.grounded_in == ()
    assert all("cockpit" not in pill.path for pill in unknown.pills)


def test_schemas_reject_extra_fields() -> None:
    with pytest.raises(ValidationError):
        TurnCandidate.model_validate(json.loads(GOOD) | {"approved": True})
