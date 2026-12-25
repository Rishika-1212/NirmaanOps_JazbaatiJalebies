"""The quantity read back must be the one said about the material, or the person is asked."""

import asyncio
from datetime import UTC, datetime

import pytest

from app.application.ports import TurnInput
from app.infrastructure.ai.rules import TEXT, RuleBasedAssistant


def understand(text):
    return asyncio.run(RuleBasedAssistant().understand(TurnInput(
        text=text, language="en", role="STOREKEEPER", now=datetime.now(UTC),
        sites=[{"id": "s", "name": "Site A"}],
        materials=[{"id": "c", "name": "Cement", "unit": "kg", "category": "CEMENT"},
                   {"id": "t", "name": "Steel", "unit": "kg", "category": "STEEL"}],
        tasks=[], workers=[], vendors=[])))


@pytest.mark.parametrize(("text", "command", "qty", "unit"), [
    ("100 bori cement aayi", "receipt.create", "100", "bag"),
    ("50 बोरी सीमेंट आई", "receipt.create", "50", "bag"),
    ("1,000 bags cement received", "receipt.create", "1000", "bag"),
    ("cement received, 40 bags", "receipt.create", "40", "bag"),
    ("2.5 ton steel used", "stock.issue", "2.5", "tonne"),
    ("12 mazdoor aaye aur 100 bori cement aayi", "receipt.create", "100", "bag"),
    ("100 bori cement 50 kg wali aayi", "receipt.create", "100", "bag"),
    ("50 kg wali 100 bori cement aayi", "receipt.create", "100", "bag"),
])
def test_quantity_belongs_to_the_material(text, command, qty, unit):
    result = understand(text)
    line = result.payload.get("lines", [result.payload])[0]
    assert (result.command, line["qty"], line["unit"]) == (command, qty, unit)


@pytest.mark.parametrize("text", [
    "20 bori cement diya, 100 bori cement aaya",
    "20 bori ya 30 bori cement aaya",
    "12 mazdoor 100 cement aaya",
])
def test_two_possible_quantities_are_asked_about(text):
    result = understand(text)
    assert result.command is None and result.needs_clarification
    assert result.reply_text == TEXT["en"]["quantity"]
