"""Read-only "where do I...?" helper.

Answers come word for word from ``routes_catalog.json``; no model is involved, so
it cannot invent a screen or a figure. It returns links and never performs the
action behind one. Users see only the routes their role may open.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from pydantic import Field, TypeAdapter

from app.conversation.dtos import Language, Role, StrictModel
from app.conversation.normaliser import canonical_text
from app.conversation.policy import must_refuse_finance
from app.conversation.templates import PHRASE_BOOK, PhraseKey

CATALOG_PATH: Final = Path(__file__).parent / "routes_catalog.json"
MAX_PILLS: Final = 3


class CatalogEntry(StrictModel):
    id: str
    path: str = Field(pattern=r"^/[a-z0-9/_-]*$")
    roles: tuple[Role, ...] = Field(min_length=1)
    keywords: tuple[str, ...] = Field(min_length=1)
    title: Mapping[Language, str]
    answer: Mapping[Language, str]


class LinkPill(StrictModel):
    label: str
    path: str


class HelpAnswer(StrictModel):
    text: str
    pills: tuple[LinkPill, ...] = ()
    grounded_in: tuple[str, ...] = ()


_GREETINGS: Final[frozenset[str]] = frozenset({
    "hi", "hii", "hello", "hey", "namaste", "namaskar", "hola",
    "good morning", "good afternoon", "good evening", "kasa ahes", "kaise ho",
})

_GREETING_REPLY: Final[Mapping[Language, str]] = {
    Language.MR: "???????! ?? ???? ????????? ??? ??? ????????????? ????? ??????? ????? ???? ??????? ????",
    Language.HI: "??????! ??? ?????? ??????? ????? ??? ??? ?? ???? ???????-?? ??????? ?? ?????? ????? ???",
    Language.HI_LATN: "Namaste! Main sirf jankari dhoondhne mein madad kar sakta hoon?kaun-si screen ya figure chahiye?",
    Language.EN: "Hello! I can help you find screens or check what a figure means. Ask about stock, attendance, sites, bills, or approvals.",
}

_FALLBACK: Final[Mapping[Language, str]] = {
    Language.MR: "याचं उत्तर माझ्याकडे नाही. खालीलपैकी काही हवं आहे का?",
    Language.HI: "इसका जवाब मेरे पास नहीं है। क्या इनमें से कुछ चाहिए?",
    Language.HI_LATN: "Iska jawab mere paas nahi hai. Kya inmein se kuch chahiye?",
    Language.EN: "I do not have an answer to that. Is it one of these?",
}


class HelpBot:
    def __init__(self, catalog: tuple[CatalogEntry, ...]) -> None:
        for entry in catalog:
            if set(entry.title) != set(Language) or set(entry.answer) != set(Language):
                raise ValueError(f"catalog entry {entry.id} must cover every language")
        self._entries = [
            (entry, tuple(f" {canonical_text(word)} " for word in entry.keywords))
            for entry in catalog
        ]

    @classmethod
    def load(cls, path: Path = CATALOG_PATH) -> HelpBot:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(TypeAdapter(tuple[CatalogEntry, ...]).validate_python(data))

    def answer(self, question: str, *, language: Language, role: Role) -> HelpAnswer:
        if must_refuse_finance(role, question):
            return HelpAnswer(text=PHRASE_BOOK.render(PhraseKey.REFUSE_FINANCE, language).text)
        words = "".join(
            c if c.isalnum() or "\u0900" <= c <= "\u0963" else " " for c in canonical_text(question)
        )
        cleaned = " ".join(words.split())
        if cleaned in _GREETINGS:
            return HelpAnswer(text=_GREETING_REPLY[language])
        padded = f" {cleaned} "
        allowed = [(entry, keys) for entry, keys in self._entries if role in entry.roles]
        ranked = sorted(
            (
                (sum(len(key.split()) for key in keys if key in padded), entry)
                for entry, keys in allowed
            ),
            key=lambda pair: -pair[0],
        )
        hits = [entry for score, entry in ranked if score > 0 and score == ranked[0][0]]
        chosen = hits[:MAX_PILLS]
        if not chosen:
            text = _FALLBACK[language]
            chosen = [entry for entry, _ in allowed[:MAX_PILLS]]
            return HelpAnswer(text=text, pills=self._pills(chosen, language))
        return HelpAnswer(
            text=chosen[0].answer[language],
            pills=self._pills(chosen, language),
            grounded_in=tuple(entry.id for entry in chosen),
        )

    @staticmethod
    def _pills(entries: list[CatalogEntry], language: Language) -> tuple[LinkPill, ...]:
        return tuple(LinkPill(label=e.title[language], path=e.path) for e in entries)
