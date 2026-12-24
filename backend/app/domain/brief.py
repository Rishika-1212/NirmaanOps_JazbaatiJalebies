"""The morning brief. Fixed sentences filled from counted facts; no model writes any of it."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.domain.common import DomainError, plain

MAX_WORDS = 110

# Most important first: later lines are dropped when the brief would be too long.
LINES: Mapping[str, tuple[tuple[str, str], ...]] = {
    "en": (
        ("cash_short_on", "Cash falls short on {cash_short_on} by ₹{cash_shortfall}."),
        ("high_risk_cases", "{high_risk_cases} high-priority checks need review."),
        ("pending_actions", "{pending_actions} entries are waiting for confirmation."),
        ("low_stock", "{low_stock} materials are short for planned work."),
        ("tasks_today", "{tasks_today} tasks are planned today."),
        ("workers_present", "{workers_present} workers were marked present on {attendance_date}."),
        ("deliveries_due", "{deliveries_due} deliveries are due today."),
        ("curing_active", "{curing_active} slabs are still curing."),
    ),
    "hi": (
        ("cash_short_on", "{cash_short_on} को ₹{cash_shortfall} कम पड़ेंगे।"),
        ("high_risk_cases", "{high_risk_cases} ज़रूरी जाँच बाकी हैं।"),
        ("pending_actions", "{pending_actions} एंट्री की पुष्टि बाकी है।"),
        ("low_stock", "तय काम के लिए {low_stock} सामान कम हैं।"),
        ("tasks_today", "आज {tasks_today} काम तय हैं।"),
        ("workers_present", "{attendance_date} को {workers_present} मज़दूर हाज़िर थे।"),
        ("deliveries_due", "आज {deliveries_due} डिलीवरी आनी हैं।"),
        ("curing_active", "{curing_active} स्लैब की तराई चल रही है।"),
    ),
    "mr": (
        ("cash_short_on", "{cash_short_on} रोजी ₹{cash_shortfall} कमी पडतील."),
        ("high_risk_cases", "{high_risk_cases} महत्त्वाच्या तपासण्या बाकी आहेत."),
        ("pending_actions", "{pending_actions} नोंदींची खात्री बाकी आहे."),
        ("low_stock", "ठरलेल्या कामासाठी {low_stock} साहित्य कमी आहे."),
        ("tasks_today", "आज {tasks_today} कामे ठरली आहेत."),
        ("workers_present", "{attendance_date} रोजी {workers_present} कामगार हजर होते."),
        ("deliveries_due", "आज {deliveries_due} डिलिव्हरी येणार आहेत."),
        ("curing_active", "{curing_active} स्लॅबचे क्युरिंग सुरू आहे."),
    ),
}
QUIET = {
    "en": "Nothing needs your attention this morning.",
    "hi": "आज सुबह कुछ भी बाकी नहीं है।",
    "mr": "आज सकाळी काहीही बाकी नाही.",
}


@dataclass(frozen=True, slots=True)
class Brief:
    text: str
    facts_json: dict[str, Any]


def build_brief(facts: Mapping[str, Any], language: str = "en") -> Brief:
    """Each line appears only if its fact is present and not zero."""
    lines = LINES.get(language, LINES["en"])
    known = {k: v for k, v in plain(facts).items() if v not in (None, 0, "0")}
    chosen: list[str] = []
    words = 0
    for key, template in lines:
        if key not in known:
            continue
        sentence = template.format_map(known)
        count = len(sentence.split())
        if words + count > MAX_WORDS:
            break
        chosen.append(sentence)
        words += count
    text = " ".join(chosen) or QUIET.get(language, QUIET["en"])
    check_numbers(text, known)
    return Brief(text, plain(facts))


def check_numbers(text: str, facts: Mapping[str, Any]) -> None:
    """Every number in the text must come from the facts."""
    number = re.compile(r"[0-9]+(?:\.[0-9]+)?")
    allowed = {n for value in facts.values() for n in number.findall(str(value))}
    stray = [n for n in number.findall(text) if n not in allowed]
    if stray:
        raise DomainError("UNTRACED_NUMBER", "The brief has a number with no source.", stray=stray)
