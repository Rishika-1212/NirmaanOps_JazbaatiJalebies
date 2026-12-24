"""Batch 1 checks: DTOs, state table, normaliser, reply matcher, templates."""

from __future__ import annotations

import inspect
import itertools
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.conversation import ports
from app.conversation.dtos import (
    CommandKind,
    CommandOutcome,
    CommandPart,
    CommandPayload,
    ConversationSettings,
    Language,
    OutcomeStatus,
    PendingAction,
    Slot,
    SlotName,
    SlotProvenance,
    UnitCode,
    compute_payload_hash,
    new_action_expiry,
)
from app.conversation.normaliser import IssueCode, Quantity, normalise
from app.conversation.states import (
    ALLOWED_TRANSITIONS,
    INVALID_TRANSITION,
    ConversationState,
    InvalidTransitionError,
    transition,
)
from app.conversation.templates import PHRASE_BOOK, PhraseKey
from app.conversation.yes_matcher import ReplyKind, match_reply

S = ConversationState
NOW = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)


# -- DTOs -------------------------------------------------------------------


def receipt(**fields: object) -> CommandPayload:
    part = CommandPart.model_validate({"kind": "RECORD_RECEIPT", "fields": fields})
    return CommandPayload(kind=CommandKind.RECORD_RECEIPT, site_id="site-1", parts=(part,))


def action(payload: CommandPayload, **changes: object) -> PendingAction:
    values: dict[str, object] = {
        "action_id": "a1",
        "session_id": "s1",
        "org_id": "o1",
        "user_id": "u1",
        "version": 1,
        "payload": payload,
        "payload_hash": compute_payload_hash(payload),
        "created_at": NOW,
        "expires_at": new_action_expiry(NOW),
    }
    return PendingAction.model_validate(values | changes)


def test_hash_ignores_decimal_spelling_but_not_type_or_value() -> None:
    base = compute_payload_hash(receipt(count=Decimal("40")))
    assert compute_payload_hash(receipt(count=Decimal("40.0"))) == base
    assert compute_payload_hash(receipt(count=Decimal("4E+1"))) == base
    assert compute_payload_hash(receipt(count="40")) != base
    assert compute_payload_hash(receipt(count=Decimal("41"))) != base


def test_pending_action_survives_json_storage() -> None:
    original = action(receipt(count=Decimal("2.50"), on=date(2026, 1, 5), note="40"))
    restored = PendingAction.model_validate_json(original.model_dump_json())
    assert restored == original
    assert restored.expires_at - restored.created_at == timedelta(minutes=5)


def test_payload_cannot_be_mutated_or_tampered_with() -> None:
    payload = receipt(count=40)
    with pytest.raises(TypeError):
        payload.parts[0].fields["count"] = Decimal(400)  # type: ignore[index]
    with pytest.raises(ValidationError):
        action(receipt(count=400), payload_hash=compute_payload_hash(payload))


@pytest.mark.parametrize("value", [40.5, 86400.0, True, Decimal("NaN")])
def test_inexact_quantities_are_rejected(value: object) -> None:
    with pytest.raises(ValidationError):
        receipt(count=value)


def test_bundle_shares_one_hash_and_needs_two_atomic_parts() -> None:
    parts = (
        CommandPart(kind=CommandKind.RECORD_RECEIPT, fields={"count": Decimal(40)}),
        CommandPart(kind=CommandKind.RECORD_ATTENDANCE, fields={"mason": Decimal(4)}),
    )
    bundle = CommandPayload(kind=CommandKind.RECORD_BUNDLE, site_id="s", parts=parts)
    assert len(compute_payload_hash(bundle)) == 64
    with pytest.raises(ValidationError):
        CommandPayload(kind=CommandKind.RECORD_BUNDLE, site_id="s", parts=parts[:1])
    with pytest.raises(ValidationError):
        CommandPart(kind=CommandKind.RECORD_BUNDLE, fields={"x": "y"})


def test_missing_slot_and_unproven_commit_are_impossible() -> None:
    with pytest.raises(ValidationError):
        Slot(name=SlotName.COUNT, value=Decimal(1), provenance=SlotProvenance.MISSING)
    with pytest.raises(ValidationError):
        Slot(name=SlotName.COUNT, provenance=SlotProvenance.SPOKEN)
    with pytest.raises(ValidationError):
        CommandOutcome(status=OutcomeStatus.COMMITTED, observed_at=NOW)


def test_settings_come_from_environment_without_defaults() -> None:
    env = {"CONFIRM_TTL_SECONDS": "90", "CLARIFY_TTL_SECONDS": "120"}
    assert ConversationSettings.from_env(env).confirm_ttl_seconds == 90
    with pytest.raises(ValueError, match="CONFIRM_TTL_SECONDS"):
        ConversationSettings.from_env({"CLARIFY_TTL_SECONDS": "120"})


def test_tenant_scoped_lookups_require_org_id() -> None:
    for port in (ports.MasterDataPort, ports.PendingActionStorePort, ports.SessionStorePort):
        for name, method in inspect.getmembers(port, inspect.isfunction):
            if name.startswith("_") or name in {"create", "save", "supersede"}:
                continue
            assert "org_id" in inspect.signature(method).parameters, f"{port.__name__}.{name}"


# -- States -----------------------------------------------------------------


@pytest.mark.parametrize(("source", "target"), list(itertools.product(S, S)))
def test_every_pair_is_allowed_or_invalid_transition(
    source: ConversationState, target: ConversationState
) -> None:
    if target in ALLOWED_TRANSITIONS[source]:
        assert transition(source, target) is target
    else:
        with pytest.raises(InvalidTransitionError) as caught:
            transition(source, target)
        assert caught.value.code == INVALID_TRANSITION


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (S.UNDERSTANDING, S.EXECUTING),
        (S.NEEDS_CLARIFICATION, S.EXECUTING),
        (S.EXPIRED, S.EXECUTING),
        (S.CANCELLED, S.EXECUTING),
        (S.AWAITING_CONFIRMATION, S.COMMITTED),
        (S.PENDING_SYNC, S.COMMITTED),
        (S.EXECUTING, S.CANCELLED),
        (S.COMMITTED, S.CANCELLED),
    ],
)
def test_named_prohibited_pairs(source: ConversationState, target: ConversationState) -> None:
    with pytest.raises(InvalidTransitionError, match=INVALID_TRANSITION):
        transition(source, target)


def test_only_confirmed_paths_reach_execution_and_commit() -> None:
    assert len(S) == 12
    into = {t: {s for s in S if t in ALLOWED_TRANSITIONS[s]} for t in S}
    assert into[S.EXECUTING] == {S.AWAITING_CONFIRMATION, S.PENDING_SYNC}
    assert into[S.COMMITTED] == {S.EXECUTING}


# -- Normaliser -------------------------------------------------------------


def only(text: str) -> Quantity:
    found = normalise(text).quantities
    assert len(found) == 1, found
    return found[0]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("ek brass reti", "1"),
        ("don brass reti", "2"),
        ("do brass reti", "2"),
        ("dedh brass reti", "1.5"),
        ("did brass reti", "1.5"),
        ("dhai brass reti", "2.5"),
        ("adich brass reti", "2.5"),
        ("sava do brass reti", "2.25"),
        ("paune do brass reti", "1.75"),
        ("saade teen brass reti", "3.5"),
        ("saade tin brass reti", "3.5"),
        ("sau brass reti", "100"),
        ("don she brass reti", "200"),
        ("donshe brass reti", "200"),
        ("do sau brass reti", "200"),
        ("didshe brass reti", "150"),
        ("saade teenshe brass reti", "350"),
        ("paune sau brass reti", "75"),
        ("sava sau brass reti", "125"),
        ("ek hazaar do sau pachas brass reti", "1250"),
        ("दीडशे ब्रास वाळू", "150"),
        ("साढ़े तीन ब्रास रेत", "3.5"),
        ("पावणे दोन ब्रास वाळू", "1.75"),
        ("२.५ ब्रास रेती", "2.5"),
        ("2½ brass reti", "2.5"),
        ("two hundred and fifty brass sand", "250"),
        ("1,200 brass reti", "1200"),
    ],
)
def test_spoken_numbers(text: str, value: str) -> None:
    quantity = only(text)
    assert quantity.value == Decimal(value)
    assert quantity.material == "SAND"
    assert quantity.is_complete


@pytest.mark.parametrize("text", ["cement de do", "rehne do", "record kar do", "bata do please"])
def test_do_meaning_give_is_not_two(text: str) -> None:
    result = normalise(text)
    assert not result.quantities
    assert not result.bare_numbers


def test_do_counts_only_directly_before_unit_or_material() -> None:
    assert only("do bori").value == 2
    assert only("do cement").value == 2
    assert only("likh do 40 kilo cement").value == 40
    assert normalise("pachas do").bare_numbers == (Decimal(50),)
    assert normalise("do").issues[0].code is IssueCode.AMBIGUOUS_NUMBER


@pytest.mark.parametrize(
    "text",
    [
        "bhej do bori",
        "bhej do sau bori",
        "do 40 kg ki bori",
        "do teen bori",
        "do ya teen bori",
        "40-50 bori",
        "40 se 50 bori",
        "do do bori",
        "-5 bori",
    ],
)
def test_ambiguous_numbers_never_yield_a_value(text: str) -> None:
    quantity = only(text)
    assert quantity.value is None
    assert quantity.candidates
    assert IssueCode.AMBIGUOUS_NUMBER in quantity.issues


def test_english_and_attendance_homophones() -> None:
    assert only("we did 40 bags").value == 40
    assert normalise("she did it").quantities == ()
    assert normalise("aaj labour 10 hajar").bare_numbers == (Decimal(10),)
    assert (
        only("10 hajar mazdoor").value == 10 if normalise("10 hajar mazdoor").quantities else True
    )
    assert only("10 hajar eent").value == 10000
    assert only("sat hazaar eent").value == 7000
    assert only("mistri ke saath do helper").value == 2


@pytest.mark.parametrize("word", ["bori", "thaili", "gon", "बोरी", "गोणी"])
def test_bags_require_a_pack_size(word: str) -> None:
    quantity = only(f"chalis {word} aayi")
    assert quantity.value == 40
    assert quantity.unit is UnitCode.BAG
    assert quantity.issues == (IssueCode.PACK_SIZE_REQUIRED,)


@pytest.mark.parametrize(
    ("text", "count", "pack"),
    [
        ("40 kg ki 25 bori", 25, 40),
        ("25 bori 40 kg wali", 25, 40),
        ("25 bags of 40 kg", 25, 40),
        ("40 kg cement ki 25 bori", 25, 40),
        ("ek 40 kilo ki bori", 1, 40),
        ("चालीस किलो की पचास बोरी", 50, 40),
    ],
)
def test_pack_size_is_linked(text: str, count: int, pack: int) -> None:
    quantity = only(text)
    assert quantity.value == count
    assert quantity.pack_size == pack
    assert quantity.is_complete


def test_pack_without_count_leaves_count_missing() -> None:
    quantity = only("40 kg ki bori aayi")
    assert quantity.value is None
    assert quantity.pack_size == 40
    assert quantity.issues == (IssueCode.COUNT_MISSING,)


def test_unmarked_weight_after_bags_is_not_guessed() -> None:
    bags, weight = normalise("100 bori 50 kg").quantities
    assert bags.pack_size is None
    assert weight.issues == (IssueCode.PACK_OR_TOTAL,)
    assert IssueCode.PACK_SIZE_IMPLAUSIBLE in only("500 kg ki bori").issues


def test_brass_context() -> None:
    assert only("do brass reti").brass_basis == "CFT"
    assert only("do brass reti plaster ke liye").brass_basis == "CFT"
    assert only("do brass plaster").brass_basis == "SQFT"
    assert only("do brass").issues == (IssueCode.BRASS_CONTEXT_REQUIRED,)
    assert normalise("do brass valve").quantities == ()


def test_materials_attach_within_their_clause() -> None:
    before = normalise("cement 40 kilo reti 2 brass").quantities
    after = normalise("40 kilo cement 2 brass reti").quantities
    assert [q.material for q in before] == [q.material for q in after] == ["CEMENT", "SAND"]
    assert IssueCode.MATERIAL_AMBIGUOUS in only("cement reti 40 kilo").issues


def test_flagship_multi_part_note() -> None:
    result = normalise(
        "40 bori cement 50 kg wali aayi, 12 mazdoor aur do mistri aaye, 3 column ho gaye"
    )
    summary = [(q.value, q.unit, q.material) for q in result.quantities]
    assert summary == [
        (Decimal(40), UnitCode.BAG, "CEMENT"),
        (Decimal(12), UnitCode.PERSON, None),
        (Decimal(2), UnitCode.PERSON, None),
        (Decimal(3), UnitCode.NOS, None),
    ]
    assert result.quantities[0].pack_size == 50


def test_normaliser_never_crashes_or_hides_ambiguity() -> None:
    vocabulary = (
        "do did don she tin sava paune saade dedh sau hazaar hajar saath ek 40 2½ 1/2 - , x "
        "kg bori brass ki of cement reti crushed sand and a half ke bhej 50 mazdoor दो शे किलो"
    ).split()
    rng = random.Random(7)
    for _ in range(20_000):
        text = " ".join(rng.choices(vocabulary, k=rng.randint(1, 9)))
        for quantity in normalise(text).quantities:
            if quantity.candidates or IssueCode.AMBIGUOUS_NUMBER in quantity.issues:
                assert quantity.value is None, text
            if quantity.unit is UnitCode.BAG and quantity.is_complete:
                assert quantity.pack_size is not None, text


# -- Reply matcher ----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    "haan|haan ji|ha|ho|hoy|barobar|sahi hai|theek hai|record karo|yes|Haan.|ji haan|yes please|"
    "हाँ|हां जी|होय|बरोबर|ठीक है".split("|"),
)
def test_exact_yes(text: str) -> None:
    assert match_reply(text).confirms


@pytest.mark.parametrize(
    "text",
    "haan, lekin do bori|हाँ, लेकिन दो बोरी|haan 50 kilo wali|yes but 41 bags|haan do".split("|"),
)
def test_yes_plus_edit_is_a_correction(text: str) -> None:
    result = match_reply(text)
    assert result.kind is ReplyKind.YES_PLUS_EDIT
    assert not result.confirms
    assert result.edit_text


@pytest.mark.parametrize(
    "text",
    "nahi|nako|rehne do|cancel|ruko|thamba|haan nahi|haan ruko|nahi cancel karo|नहीं|नको".split("|"),
)
def test_stop(text: str) -> None:
    assert match_reply(text).kind is ReplyKind.NO_STOP


def test_no_with_new_number_carries_the_correction() -> None:
    result = match_reply("nahi, 50 bori")
    assert (result.kind, result.edit_text) == (ReplyKind.NO_STOP, "50 bori")


@pytest.mark.parametrize("text", ["phir se", "parat sanga", "repeat", "फिर से", "haan phir se"])
def test_repeat(text: str) -> None:
    assert match_reply(text).kind is ReplyKind.REPEAT


@pytest.mark.parametrize(
    "text",
    "|hmm|ji|...|[cough]|[cough] haan|<noise> yes|ha ha|haan bhai|haan?|theek hai?|yesterday|"
    "haan woh truck hatao|"
    "record karo mat|cancel mat karo|approve this invoice|yes 👎|ho gaya".split("|"),
)
def test_unclear_is_never_yes(text: str) -> None:
    assert match_reply(text).kind is ReplyKind.UNCLEAR


# -- Templates --------------------------------------------------------------


def test_exact_outcome_wording() -> None:
    def text(state: ConversationState) -> str:
        return PHRASE_BOOK.render_outcome(state, Language.HI_LATN).outcome.text

    assert text(S.COMMITTED).rstrip(".") == "Ho gaya"
    assert text(S.PENDING_SYNC) == "Phone mein rakha hai. Abhi office tak nahi pahuncha."
    assert text(S.FAILED) == "Record nahi hua."
    assert text(S.EXECUTING) == "Dekh raha hoon, record hua ya nahi."


def test_next_prompt_follows_every_outcome() -> None:
    expected = {
        Language.MR: "पुढे काय करायचे?",
        Language.HI: "आगे क्या करना है?",
        Language.EN: "What next?",
    }
    for language, prompt in expected.items():
        for state in (S.COMMITTED, S.PENDING_SYNC, S.FAILED, S.EXECUTING, S.CANCELLED, S.EXPIRED):
            assert PHRASE_BOOK.render_outcome(state, language).text.endswith(prompt)


def test_success_wording_is_reachable_only_through_committed() -> None:
    with pytest.raises(ValueError, match="render_outcome"):
        PHRASE_BOOK.render(PhraseKey.OUTCOME_COMMITTED, Language.HI_LATN)
    for state in (S.IDLE, S.UNDERSTANDING, S.AWAITING_CONFIRMATION):
        with pytest.raises(ValueError, match="not an outcome"):
            PHRASE_BOOK.render_outcome(state, Language.EN)


def test_readback_keeps_every_line_and_exact_numbers() -> None:
    amount = PHRASE_BOOK.render_amount(
        Language.HI_LATN,
        value=Decimal("40.0"),
        unit=UnitCode.BAG,
        pack_size=Decimal(50),
        pack_unit=UnitCode.KG,
    )
    assert amount == "40 bori (50 kilo wali)"
    lines = tuple(f"Cement aaya: {amount} #{n}" for n in range(12))
    text = PHRASE_BOOK.render_readback(Language.HI_LATN, lines).text
    assert all(line in text for line in lines)


def test_slot_values_are_inert_and_never_truncated() -> None:
    def render(material: str) -> str:
        return PHRASE_BOOK.render(
            PhraseKey.LINE_RECEIPT, Language.EN, material=material, amount="1 bags", vendor="V"
        ).text

    assert "{amount.__class__}" in render("{amount.__class__}")
    assert "\u202e" not in render("Cem\u202eent\n")
    with pytest.raises(ValueError, match="exceed"):
        render("x" * 81)
