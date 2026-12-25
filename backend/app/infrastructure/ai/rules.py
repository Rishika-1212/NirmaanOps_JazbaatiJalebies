"""Built-in ``ConversationAndAIPort``: fixed patterns, no model, works offline.

It handles short typed messages such as "40 bags cement received" in English, Hindi or Marathi
words, and asks when anything is unclear. Voice and document reading need the AI module, which
replaces this class through ``AI_ADAPTER``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from itertools import pairwise
from typing import Any

from rapidfuzz import fuzz, process

from app.application.errors import AppError
from app.application.ports import Row, TurnInput, TurnResult, TwistResult

ACTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("receipt.create", ("received", "receive", "came", "arrived", "aaya", "aya", "aaye", "aali",
                        "aale", "ala", "aayi", "ayi", "mila", "mili", "milali", "utra", "आया",
                        "आई", "आयी", "मिली", "आये", "आए", "मिला", "आले",
                        "आली", "आला", "मिळाले")),
    ("stock.issue", ("issued", "issue", "used", "use", "gave", "diya", "laga", "lagaya", "vaparla",
                     "vaparle", "dila", "दिया", "लगा", "लगाया", "वापरले", "दिले", "दिला")),
)
UNIT_WORDS = {
    "bag": "bag", "bags": "bag", "bori": "bag", "boriyan": "bag", "goni": "bag", "gonya": "bag",
    "बोरी": "bag", "बोरियां": "bag", "गोणी": "bag", "गोण्या": "bag", "kg": "kg", "kilo": "kg",
    "किलो": "kg", "ton": "tonne", "tonne": "tonne", "tonnes": "tonne", "टन": "tonne",
    "brass": "brass", "ब्रास": "brass", "cft": "cft", "m3": "m3", "nos": "nos", "piece": "nos",
    "pieces": "nos", "pcs": "nos", "नग": "nos",
}
MATERIAL_WORDS = {"simit": "cement", "सीमेंट": "cement", "सिमेंट": "cement", "reti": "sand",
                  "ret": "sand", "valu": "sand", "रेत": "sand", "वाळू": "sand", "gitti": "aggregate",
                  "khadi": "aggregate", "गिट्टी": "aggregate", "खडी": "aggregate",
                  "sariya": "steel", "saliya": "steel", "सरिया": "steel", "सळई": "steel",
                  "eent": "brick", "vit": "brick", "ईंट": "brick", "वीट": "brick"}
TEXT = {
    "en": {"help": "Tell me what came or was used, for example: 40 bags cement received.",
           "material": "Which material was it?", "site": "Which site is this for?",
           "unit": "What unit is that quantity in?",
           "quantity": "I heard more than one quantity. Please say one entry at a time.",
           "receipt.create": "Received {qty} {unit} of {material} at {site}. Save this?",
           "stock.issue": "Used {qty} {unit} of {material} at {site}. Save this?"},
    "hi": {"help": "बताइए क्या आया या क्या लगा, जैसे: 40 बोरी सीमेंट आया।",
           "material": "कौन सा सामान?", "site": "किस साइट के लिए?", "unit": "यह मात्रा किस यूनिट में है?",
           "quantity": "एक से ज़्यादा मात्रा सुनाई दी। एक बार में एक ही एंट्री बोलिए।",
           "receipt.create": "{site} पर {qty} {unit} {material} आया। सेव करें?",
           "stock.issue": "{site} पर {qty} {unit} {material} लगा। सेव करें?"},
    "mr": {"help": "काय आले किंवा काय वापरले ते सांगा, उदा: 40 गोणी सिमेंट आले.",
           "material": "कोणते साहित्य?", "site": "कोणत्या साइटसाठी?",
           "unit": "हे प्रमाण कोणत्या युनिटमध्ये आहे?",
           "quantity": "एकापेक्षा जास्त प्रमाण ऐकू आले. एका वेळी एकच नोंद सांगा.",
           "receipt.create": "{site} येथे {qty} {unit} {material} आले. सेव्ह करायचे?",
           "stock.issue": "{site} येथे {qty} {unit} {material} वापरले. सेव्ह करायचे?"},
}
CLOSED_WORDS = {"rain", "raining", "closed", "shut", "strike", "band", "baarish", "paus", "बारिश",
                "पाऊस", "बंद", "संप"}
AWAY_WORDS = {"absent", "leave", "missing", "sick", "chutti", "छुट्टी", "सुट्टी", "गैरहाज़िर"}
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _words(text: str) -> list[str]:
    return re.findall(r"[^\s,;:!?।()]+", text.casefold().translate(DIGITS))


NUMBER = re.compile(r"[0-9]+(\.[0-9]{1,3})?")
CLAUSE = re.compile(r"[,;!?।\n]|\.(?!\d)|\s(?:aur|and|ani|aani|और|आणि)\s")


def _command(words: Sequence[str]) -> str | None:
    return next((c for c, names in ACTIONS if set(names) & set(words)), None)


def _amounts(words: Sequence[str]) -> list[tuple[str, str]]:
    """Numbers said directly before a unit. "100 bori 50 kg wali" is 100 bags; 50 kg is the pack."""
    pairs = [(a, UNIT_WORDS[b]) for a, b in pairwise(words)
             if NUMBER.fullmatch(a) and b in UNIT_WORDS]
    bags = [p for p in pairs if p[1] == "bag"]
    return bags if bags and all(p[1] in ("bag", "kg") for p in pairs) else pairs


def _best(text: str, rows: Sequence[Row]) -> Row | None:
    """The named record, only if one is clearly the best match."""
    hits = process.extract(text, [r["name"].casefold() for r in rows],
                           scorer=fuzz.partial_token_set_ratio, limit=2, score_cutoff=85)
    if not hits or (len(hits) > 1 and hits[0][1] == hits[1][1]):
        return None
    return rows[hits[0][2]]


class RuleBasedAssistant:
    mode: str | None = None

    async def transcribe(self, audio: bytes, mime: str, language: str,
                         duration_seconds: float | None = None) -> str:
        raise AppError(503, "VOICE_NOT_CONFIGURED", "Voice is not set up yet. Please type instead.",
                       "error.voice.not_configured")

    async def understand(self, turn: TurnInput) -> TurnResult:
        say = TEXT.get("hi" if turn.language == "hinglish" else turn.language, TEXT["en"])
        # "1,000" is one number, and its comma does not end a clause.
        said = re.sub(r"(?<=\d),(?=\d)", "", turn.text.casefold().translate(DIGITS))
        words = _words(said)
        numbers = [w for w in words if NUMBER.fullmatch(w)]
        if _command(words) is None or not numbers:
            return TurnResult(say["help"])

        # The quantity must belong to the action: in "12 mazdoor aaye aur 100 bori cement aayi",
        # 12 is people. Two possible entries, or two possible quantities, are asked about.
        entries = [c for c in map(_words, CLAUSE.split(said)) if _command(c) and _amounts(c)]
        clause = entries[0] if len(entries) == 1 else words
        amounts = _amounts(clause)
        if len(entries) > 1 or len(amounts) > 1 or (not amounts and len(numbers) > 1):
            return TurnResult(say["quantity"], needs_clarification=True)
        number, unit = amounts[0] if amounts else (
            numbers[0], next((UNIT_WORDS[w] for w in words if w in UNIT_WORDS), None))
        command = _command(clause)
        assert command is not None

        text = " ".join(MATERIAL_WORDS.get(w, w) for w in words)
        near = " ".join(MATERIAL_WORDS.get(w, w) for w in clause)
        material = next((m for t in (near, text) if (
            m := _best(t, turn.materials) or self._by_category(t, turn.materials))), None)
        if material is None:
            return TurnResult(say["material"], needs_clarification=True)
        site = turn.sites[0] if len(turn.sites) == 1 else _best(text, turn.sites)
        if site is None:
            return TurnResult(say["site"], needs_clarification=True)
        if unit is None:
            return TurnResult(say["unit"], needs_clarification=True)

        line = {"material_id": material["id"], "qty": number, "unit": unit}
        payload: dict[str, Any] = {"site_id": site["id"]}
        payload |= {"lines": [line]} if command == "receipt.create" else line
        reply = say[command].format(qty=number, unit=unit, material=material["name"],
                                    site=site["name"])
        return TurnResult(reply, command, payload)

    @staticmethod
    def _by_category(text: str, materials: Sequence[Row]) -> Row | None:
        found = [m for m in materials if m["category"].casefold() in text]
        return found[0] if len(found) == 1 else None

    async def parse_twist(self, turn: TurnInput) -> TwistResult:
        """Understands site closures and missing workers. Anything else becomes a question."""
        words = _words(turn.text)
        text = " ".join(words)
        days = next((int(n) for n in re.findall(r"\b([0-9]{1,2}) (?:day|days|din|दिन|दिवस)", text)),
                    1)
        period = {"from_date": turn.now.date().isoformat(),
                  "to_date": turn.now.date().fromordinal(
                      turn.now.date().toordinal() + days - 1).isoformat()}
        site = _best(text, turn.sites)
        if CLOSED_WORDS & set(words):
            if site is None:
                return TwistResult([], True, "Which site is affected?")
            return TwistResult([{"type": "site_status", "site_id": site["id"], **period}])
        if AWAY_WORDS & set(words):
            worker = _best(text, turn.workers)
            if worker is None:
                return TwistResult([], True, "Which worker is away?")
            return TwistResult([{"type": "worker_availability", "worker_ids": [worker["id"]],
                                 **period}])
        return TwistResult([], True, "What changed: a site, a worker, a delivery or a payment?")

    async def extract_document(self, content: bytes, mime: str) -> TurnResult:
        return TurnResult("")  # reading documents needs the AI module
