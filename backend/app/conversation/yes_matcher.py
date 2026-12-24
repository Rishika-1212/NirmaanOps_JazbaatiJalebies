"""Whole-utterance matcher for the confirmation turn.

``YES`` is returned only when the entire utterance, after trimming polite
fillers, equals one listed phrase. Everything uncertain is ``UNCLEAR``: asking
again costs one tap, a false yes writes a wrong record.

Address words (bhai, sir, dada) are not fillers, because "haan bhai" is usually
said to the person standing next to the speaker. "ha ha" is laughter. A trailing
question mark makes it a question.
"""

from __future__ import annotations

import re
import unicodedata
from enum import StrEnum
from typing import Final

from app.conversation.dtos import StrictModel
from app.conversation.normaliser import MAX_INPUT_CHARS, canonical_text, normalise


class ReplyKind(StrEnum):
    YES = "YES"
    YES_PLUS_EDIT = "YES_PLUS_EDIT"
    NO_STOP = "NO_STOP"
    REPEAT = "REPEAT"
    UNCLEAR = "UNCLEAR"


class ReplyMatch(StrictModel):
    """``edit_text`` is what followed the yes/no and should be re-understood.

    A ``NO_STOP`` that carries ``edit_text`` ("nahi, 50 bori") is a correction:
    the current version must not run, but the speaker is not abandoning it.
    """

    kind: ReplyKind
    edit_text: str | None = None

    @property
    def confirms(self) -> bool:
        return self.kind is ReplyKind.YES


Phrase = tuple[str, ...]
_WORD = re.compile(r"[^\W_]+(?:[\u0900-\u0963]+[^\W_]*)*")


def _words(text: str) -> Phrase:
    return tuple(_WORD.findall(canonical_text(text)))


def _phrases(source: str) -> frozenset[Phrase]:
    return frozenset(_words(item) for item in source.split(","))


# Spelling variants below are the same spoken phrase as different recognisers
# write it. Do not add new phrases without a safety case.
YES_PHRASES: Final = _phrases(
    "haan, han, haa, haan ji, ha, ho, hoy, barobar, sahi hai, sahi he, theek hai, thik hai, "
    "theek he, thik he, record karo, yes, "
    "हां, हां जी, हो, होय, बरोबर, सही है, ठीक है, रिकॉर्ड करो, यस"
)
STOP_PHRASES: Final = _phrases(
    "nahi, nahin, nahi ji, nako, rehne do, rahne do, cancel, cancel karo, cancel kara, ruko, "
    "thamba, no, stop, नहीं, नहीं जी, नाही, नको, रहने दो, कैंसिल, कैंसल, कॅन्सल, रुको, थांबा"
)
REPEAT_PHRASES: Final = _phrases(
    "phir se, fir se, phir se bolo, fir se bolo, parat sanga, repeat, repeat karo, "
    "फिर से, फिर से बोलो, परत सांगा, रिपीट"
)

_FILLERS: Final = frozenset(
    word[0] for word in _phrases("ji, please, plz, krupaya, kripya, zara, जी, प्लीज, कृपया, जरा")
)
_CONNECTORS: Final = frozenset(
    word[0]
    for word in _phrases(
        "lekin, magar, par, pan, but, parantu, only, sirf, fakt, except, लेकिन, मगर, पर, पण, "
        "परंतु, सिर्फ, फक्त"
    )
)
_HALT_WORDS: Final = _phrases("cancel, ruko, thamba, stop, कैंसिल, कैंसल, कॅन्सल, रुको, थांबा")
_NEGATORS: Final = frozenset(
    word[0] for word in _phrases("mat, nahi, nahin, nako, not, मत, नहीं, नाही, नको")
)
# Recogniser tags such as [cough] or <noise>.
_NOISE_TAG = re.compile(r"\[[^\]]*\]|<[^>]*>|\([^)]*\)|\*[^*]*\*")


def _trim(words: Phrase) -> Phrase:
    start, end = 0, len(words)
    while start < end and words[start] in _FILLERS:
        start += 1
    while end > start and words[end - 1] in _FILLERS:
        end -= 1
    return words[start:end]


def _leading(words: Phrase, phrases: frozenset[Phrase]) -> int:
    """Length of the longest listed phrase the utterance starts with."""
    return max((len(p) for p in phrases if words[: len(p)] == p), default=0)


def _describes_change(text: str) -> bool:
    found = normalise(text)
    return bool(found.quantities or found.bare_numbers or found.materials or found.issues)


def match_reply(utterance: str) -> ReplyMatch:
    """Classify the reply to a read-back. Never raises on odd input."""
    unclear = ReplyMatch(kind=ReplyKind.UNCLEAR)
    if len(utterance) > MAX_INPUT_CHARS or _NOISE_TAG.search(utterance):
        return unclear
    if any(unicodedata.category(ch) == "So" for ch in utterance):
        return unclear  # an emoji can reverse the meaning of a typed "yes"

    words = _trim(_words(utterance))
    if not words:
        return unclear
    is_question = "?" in canonical_text(utterance)

    if words in REPEAT_PHRASES:
        return ReplyMatch(kind=ReplyKind.REPEAT)
    if words in STOP_PHRASES:
        return ReplyMatch(kind=ReplyKind.NO_STOP)
    if words in YES_PHRASES:
        return unclear if is_question else ReplyMatch(kind=ReplyKind.YES)

    if length := _leading(words, YES_PHRASES):
        return _after_yes(_trim(words[length:]))
    if length := _leading(words, STOP_PHRASES):
        return _after_stop(words[:length], _trim(words[length:]))
    return unclear


def _after_yes(rest: Phrase) -> ReplyMatch:
    """The utterance began with a yes and then kept going. It is never a yes."""
    if rest in STOP_PHRASES:
        return ReplyMatch(kind=ReplyKind.NO_STOP)
    if rest in REPEAT_PHRASES:
        return ReplyMatch(kind=ReplyKind.REPEAT)
    has_connector = bool(rest) and rest[0] in _CONNECTORS
    if has_connector:
        rest = _trim(rest[1:])
        if rest in STOP_PHRASES:
            return ReplyMatch(kind=ReplyKind.NO_STOP)
    edit = " ".join(rest)
    if has_connector or _describes_change(edit):
        return ReplyMatch(kind=ReplyKind.YES_PLUS_EDIT, edit_text=edit or None)
    return ReplyMatch(kind=ReplyKind.UNCLEAR)


def _after_stop(stop: Phrase, rest: Phrase) -> ReplyMatch:
    if stop[:1] in _HALT_WORDS and rest and rest[0] in _NEGATORS:
        return ReplyMatch(kind=ReplyKind.UNCLEAR)  # "cancel mat karo"
    if rest and rest[0] in _CONNECTORS:
        rest = _trim(rest[1:])
    edit = " ".join(rest)
    if edit and _describes_change(edit):
        return ReplyMatch(kind=ReplyKind.NO_STOP, edit_text=edit)
    return ReplyMatch(kind=ReplyKind.NO_STOP)
