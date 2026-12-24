"""Deterministic numbers and units for Marathi, Hindi, Hinglish and English.

Design rule: when speech is ambiguous this module reports the ambiguity and
leaves ``value`` empty. It never picks the likelier reading, because a wrong
number that sounds confident is worse than one extra question.

Words that are also ordinary words are guarded:

* ``do`` (two / "give") counts only directly before a unit or material, or after
  a fraction prefix as in ``sava do``.
* ``did`` (one and a half / English "did"), ``tera`` and ``bara`` count only
  directly before a unit.
* ``hajar`` (thousand / "present") and ``saath`` (sixty / "with") are guarded too.
"""

# The cardinal tables read one decade per line, so they are allowed to run long.
# ruff: noqa: E501

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final

from pydantic import Field

from app.conversation.dtos import BrassBasis, ExactDecimal, StrictModel, UnitCode

MAX_INPUT_CHARS: Final = 2000
MAX_PACK_KG: Final = Decimal(100)


class IssueCode(StrEnum):
    AMBIGUOUS_NUMBER = "AMBIGUOUS_NUMBER"
    INCOMPLETE_NUMBER = "INCOMPLETE_NUMBER"
    COUNT_MISSING = "COUNT_MISSING"
    UNIT_REQUIRED = "UNIT_REQUIRED"
    PACK_SIZE_REQUIRED = "PACK_SIZE_REQUIRED"
    PACK_SIZE_IMPLAUSIBLE = "PACK_SIZE_IMPLAUSIBLE"
    PACK_OR_TOTAL = "PACK_OR_TOTAL"
    BRASS_CONTEXT_REQUIRED = "BRASS_CONTEXT_REQUIRED"
    MATERIAL_AMBIGUOUS = "MATERIAL_AMBIGUOUS"


class Quantity(StrictModel):
    """``material`` is a generic lexicon hint, not a master-data ID."""

    text: str
    value: ExactDecimal | None
    unit: UnitCode | None
    noun: str | None = None
    material: str | None = None
    pack_size: ExactDecimal | None = None
    pack_unit: UnitCode | None = None
    brass_basis: BrassBasis | None = None
    approximate: bool = False
    candidates: tuple[ExactDecimal, ...] = ()
    issues: tuple[IssueCode, ...] = ()

    @property
    def is_complete(self) -> bool:
        return self.value is not None and not self.issues


class NumberIssue(StrictModel):
    """An unusable number phrase that was not attached to any unit."""

    code: IssueCode
    text: str
    candidates: tuple[ExactDecimal, ...] = ()


class NormalisedUtterance(StrictModel):
    text: str
    quantities: tuple[Quantity, ...] = ()
    bare_numbers: tuple[ExactDecimal, ...] = ()
    materials: tuple[str, ...] = ()
    issues: tuple[NumberIssue, ...] = Field(default=())


# --------------------------------------------------------------------------
# Text canonicalisation (shared with yes_matcher)
# --------------------------------------------------------------------------

_VULGAR = {"½": " 1/2 ", "¼": " 1/4 ", "¾": " 3/4 "}
_NUKTA = "\u093c"
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))


def canonical_text(text: str) -> str:
    """Case-fold and collapse spellings that sound identical.

    Drops the nukta, maps chandrabindu to anusvara and converts Devanagari
    digits, so differently typed forms of one spoken word compare equal.
    """
    # Before NFKC, which would turn "2½" into "21⁄2".
    for glyph, plain in _VULGAR.items():
        text = text.replace(glyph, plain)
    text = unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH)
    text = unicodedata.normalize("NFD", text).replace(_NUKTA, "").replace("\u0901", "\u0902")
    text = unicodedata.normalize("NFC", text).casefold()
    text = "".join(
        str(unicodedata.digit(ch)) if ch.isdigit() and not ch.isascii() else ch for ch in text
    )
    return " ".join(text.split())


# --------------------------------------------------------------------------
# Number lexicon
# --------------------------------------------------------------------------

# One entry per value from 0 to 99, in order; "/" separates spelling variants.
_HI_DEVA = """
शून्य एक दो तीन चार पांच/पाँच छह/छः/छे/छ सात आठ नौ
दस ग्यारह बारह तेरह चौदह पंद्रह/पन्द्रह सोलह सत्रह अठारह उन्नीस
बीस इक्कीस बाईस/बाइस तेईस/तेइस चौबीस पच्चीस छब्बीस सत्ताईस/सत्ताइस अट्ठाईस/अठाईस उनतीस
तीस इकतीस/इकत्तीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस
चालीस इकतालीस बयालीस तैंतालीस चौवालीस/चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास
पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन/अठावन उनसठ
साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर
सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी/उनासी
अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी/अठासी नवासी
नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे/पंचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे
"""
_MR_DEVA = """
शून्य एक दोन तीन चार पाच सहा सात आठ नऊ
दहा अकरा बारा तेरा चौदा पंधरा सोळा सतरा अठरा एकोणीस
वीस एकवीस बावीस तेवीस चोवीस पंचवीस सव्वीस सत्तावीस अठ्ठावीस/अठावीस एकोणतीस
तीस एकतीस बत्तीस तेहतीस चौतीस पस्तीस छत्तीस सदतीस अडतीस एकोणचाळीस
चाळीस एक्केचाळीस बेचाळीस त्रेचाळीस चव्वेचाळीस पंचेचाळीस सेहेचाळीस सत्तेचाळीस अठ्ठेचाळीस एकोणपन्नास
पन्नास एक्कावन्न बावन्न त्रेपन्न चोपन्न पंचावन्न छप्पन्न सत्तावन्न अठ्ठावन्न एकोणसाठ
साठ एकसष्ट बासष्ट त्रेसष्ट चौसष्ट पासष्ट सहासष्ट सदुसष्ट अडुसष्ट एकोणसत्तर
सत्तर एक्काहत्तर बाहत्तर त्र्याहत्तर चौऱ्याहत्तर पंच्याहत्तर शहात्तर सत्त्याहत्तर अठ्ठ्याहत्तर एकोणऐंशी
ऐंशी एक्क्याऐंशी ब्याऐंशी त्र्याऐंशी चौऱ्याऐंशी पंच्याऐंशी शहाऐंशी सत्त्याऐंशी अठ्ठ्याऐंशी एकोणनव्वद
नव्वद एक्क्याण्णव ब्याण्णव त्र्याण्णव चौऱ्याण्णव पंच्याण्णव शहाण्णव सत्त्याण्णव अठ्ठ्याण्णव नव्व्याण्णव
"""
_HI_LATN = """
shunya/zero ek/aek do teen/tin char/chaar paanch/panch/paach chhe/chhah/chheh/chhai saat/sat aath/aat nau
das/dus gyarah/gyara barah/baarah/bara terah/tera chaudah/chauda pandrah/pandra solah/sola satrah/satra atharah/athara unnis/unnees
bis/bees ikkis/ikkees bais/baais/baees teis/teyis/teees chaubis/chaubees pachis/pachees/pachchis chhabbis/chabbis/chhabbees sattais/satais atthais/athais/atthaees untis/unnatis/untees
tis/tees ikattis/iktis/ikatees battis/battees taintis/tetis/taintees chauntis/chautis/chauntees paintis/paitis/paintees chhattis/chattis/chhattees saintis/saitis/saintees adtis/artis/adtees untalis/untalees
chalis/chaalis/chalees/chaalees iktalis/iktalees bayalis/bayalees taintalis/taintalees chauvalis/chavalis/chauvalees paintalis/paintalees chhiyalis/chiyalis/chhiyalees saintalis/saintalees adtalis/artalis/adtalees unchas/unchaas
pachas/pachaas ikyavan ikkyavan/bavan/baavan tirpan/tirepan chauvan/chauwan pachpan chhappan/chappan sattavan/satavan atthavan/athavan unsath
saath/sath iksath basath/baasath tirsath chaunsath/chausath painsath/paisath chhiyasath/chiyasath sadsath/sarsath adsath/arsath unhattar
sattar ikhattar bahattar tihattar chauhattar pachhattar/pachattar chhihattar/chihattar satahattar athhattar/athattar unyasi/unasi
assi ikyasi bayasi tirasi chaurasi pachasi chhiyasi/chiyasi sattasi atthasi/athasi navasi
nabbe/nabbey ikyanve banve/baanve tiranve chauranve pachanve/panchanve chhiyanve/chiyanve sattanve atthanve ninyanve
"""
_MR_LATN = """
shunya ek don tin/teen char/chaar pach/paach/pch saha/sahaa sat/saat aath nau/nav
daha/dahaa akra/akara bara/baara tera/teraa chauda/chavda pandhra/pandhara sola satra/satara athra/athara ekonis/ekonees
vis/vees ekvis/ekvees bavis/baavis/bavees tevis/tevees chovis/chovees panchvis/pachvis/panchvees savvis/savvees sattavis/sattavees atthavis/athavis ekontis/ekontees
tis/tees ektis/ekattis battis tehtis/tehatis chautis pastis/pastees chhattis/chattis sadtis/sadatis adtis/adatis ekonchalis
chalis/chaalis ekkechalis/ekechalis bechalis trechalis chavvechalis/chavechalis panchechalis/pachechalis sehechalis/shechalis sattechalis atthechalis ekonpannas
pannas/pannaas ekkavanna/ekavanna bavanna trepanna/tripanna chopanna panchavanna/pachavanna chhappanna/chappanna sattavanna atthavanna ekonsath
saath/sath eksasht/eksashta basasht/basashta tresasht/tresashta chausasht/chausashta pasasht/pasashta sahasasht/sahasashta sadusasht/sadusashta adusasht/adusashta ekonsattar
sattar ekkahattar/ekahattar bahattar tryahattar/tyahattar chauryahattar panchyahattar/pachyahattar shahattar sattyahattar atthyahattar ekonaishi
aishi/ainshi/ainshee ekkyaishi/ekyaishi byaishi tryaishi chauryaishi panchyaishi/pachyaishi shahaishi sattyaishi atthyaishi ekonnavvad
navvad/navad ekkyannav/ekyannav byannav tryannav chauryannav panchyannav/pachyannav shahannav sattyannav atthyannav navvyannav
"""
_EN_ONES = """zero one two three four five six seven eight nine ten eleven twelve thirteen
fourteen fifteen sixteen seventeen eighteen nineteen"""
_EN_TENS = "twenty thirty forty/fourty fifty sixty seventy eighty ninety"


class _Kind(StrEnum):
    CARDINAL = "CARDINAL"
    FRACTION = "FRACTION"
    PREFIX = "PREFIX"
    MULTIPLIER = "MULTIPLIER"


class _Guard(StrEnum):
    NONE = "NONE"
    UNIT_OR_MATERIAL = "UNIT_OR_MATERIAL"
    UNIT_ONLY = "UNIT_ONLY"


@dataclass(frozen=True, slots=True)
class _Num:
    kind: _Kind
    value: Decimal
    guard: _Guard = _Guard.NONE
    english: bool = False


_UNIT_OR_MATERIAL_WORDS = ("do", "दो", "saath", "sath")
_UNIT_ONLY_WORDS = ("did", "tera", "bara", "तेरा", "sat", "nav", "half", "pav", "paav", "पाव")

_FRACTIONS = {
    "1.5": "dedh dedhh daidh derh deedh did deed डेढ़ दीड",
    "2.5": "dhai dhaai adhai adich adeech adhich ढाई अढ़ाई अडीच",
    "0.5": "aadha adha aadhi adhi ardha ardhi half आधा आधी अर्धा अर्धी",
    "0.25": "pav paav quarter पाव",
}
_PREFIXES = {
    "0.25": "sava savva sawa sawwa सवा सव्वा",
    "-0.25": "paune pavne pauna paun पौने पावणे पौन पाऊण",
    "0.5": "saade sade saadhe sadhe saadhey साढ़े साडे",
}
_MULTIPLIERS = {
    "100": "sau shambhar shambar hundred सौ शंभर",
    "1000": "hazaar hazar hajar hajaar thousand हजार",
    "100000": "lakh laakh lac लाख",
    "10000000": "crore karod koti करोड़ कोटी",
}
_THREE_QUARTER_PREFIX = Decimal("-0.25")
_HALF_PREFIX = Decimal("0.5")
_HUNDRED = Decimal(100)

# "she" means hundred only after a digit word. As a separate token it is never
# looked up on its own, so the English pronoun stays a pronoun.
_SHE = ("she", "शे")
_SHE_STEMS: Final[Mapping[str, int | str]] = {
    "ek": 1, "don": 2, "tin": 3, "teen": 3, "char": 4, "chaar": 4, "pach": 5, "paach": 5,
    "saha": 6, "sat": 7, "saat": 7, "aath": 8, "nau": 9, "nav": 9, "did": "1.5",
    "deed": "1.5", "adich": "2.5", "adeech": "2.5",
    "एक": 1, "दोन": 2, "तीन": 3, "चार": 4, "पाच": 5, "सहा": 6, "सात": 7, "आठ": 8,
    "नऊ": 9, "दीड": "1.5", "अडीच": "2.5",
}  # fmt: skip


def _build_numbers() -> dict[str, _Num]:
    table: dict[str, _Num] = {}

    def add(word: str, entry: _Num) -> None:
        word = canonical_text(word)
        if word in _UNIT_OR_MATERIAL_WORDS or entry.value == 1000 and word == "hajar":
            entry = _Num(entry.kind, entry.value, _Guard.UNIT_OR_MATERIAL, entry.english)
        elif word in _UNIT_ONLY_WORDS:
            entry = _Num(entry.kind, entry.value, _Guard.UNIT_ONLY, entry.english)
        if table.setdefault(word, entry) != entry:
            raise RuntimeError(f"number word has two meanings: {word}")

    for block in (_HI_DEVA, _MR_DEVA, _HI_LATN, _MR_LATN):
        rows = block.split()
        if len(rows) != 100:
            raise RuntimeError(f"cardinal table must have 100 entries, found {len(rows)}")
        for number, variants in enumerate(rows):
            for word in variants.split("/"):
                add(word, _Num(_Kind.CARDINAL, Decimal(number), english=word == "zero"))
    for number, word in enumerate(_EN_ONES.split()):
        add(word, _Num(_Kind.CARDINAL, Decimal(number), english=True))
    for index, variants in enumerate(_EN_TENS.split(), start=2):
        for word in variants.split("/"):
            add(word, _Num(_Kind.CARDINAL, Decimal(index * 10), english=True))
    for kind, groups in (
        (_Kind.FRACTION, _FRACTIONS),
        (_Kind.PREFIX, _PREFIXES),
        (_Kind.MULTIPLIER, _MULTIPLIERS),
    ):
        for value, words in groups.items():
            for word in words.split():
                english = word in {"hundred", "thousand"}
                add(word, _Num(kind, Decimal(value), english=english))
    return table


# --------------------------------------------------------------------------
# Units, materials, connectors
# --------------------------------------------------------------------------


def _lexicon(source: Mapping[str, str]) -> dict[str, str]:
    """``{code: "word, two words, ..."}`` to ``{canonical word: code}``."""
    table: dict[str, str] = {}
    for code, words in source.items():
        for word in words.split(","):
            key = canonical_text(word)
            if table.setdefault(key, code) != code:
                raise RuntimeError(f"lexicon word has two meanings: {key}")
    return table


_UNITS = _lexicon(
    {
        UnitCode.BAG: "bori, boriya, boriyan, bories, boris, thaili, thailiyan, theli, thaila, "
        "thaile, gon, goni, gonya, bag, bags, katta, katte, pishvi, pishvya, pote, poti, "
        "बोरी, बोरियां, बोरिया, बोऱ्या, थैली, थैलियां, थैला, थैले, गोण, गोणी, गोण्या, बैग, बॅग, "
        "कट्टा, कट्टे, पिशवी, पिशव्या, पोते, पोती",
        UnitCode.KG: "kg, kgs, kilo, kilos, kilogram, kilograms, किलो, केजी, किलोग्राम, किलोग्रॅम",
        UnitCode.QUINTAL: "quintal, quintals, kuntal, क्विंटल, कुंटल",
        UnitCode.TONNE: "ton, tons, tonne, tonnes, tan, mt, टन",
        UnitCode.BRASS: "brass, braas, bras, ब्रास",
        UnitCode.CFT: "cft, cubic feet, cubic foot, cubic ft, cu ft, ghan foot, ghan fut, "
        "घन फुट, घन फीट, घनफूट",
        UnitCode.CUM: "cum, cu m, m3, cubic metre, cubic meter, cubic metres, cubic meters, "
        "ghan meter, घन मीटर, घनमीटर",
        UnitCode.SQFT: "sqft, sft, sq ft, square feet, square foot, varg foot, varg fut, "
        "chauras fut, वर्ग फुट, वर्ग फीट, चौरस फूट",
        UnitCode.SQM: "sqm, sq m, m2, square metre, square meter, square metres, square meters, "
        "वर्ग मीटर, चौरस मीटर",
        UnitCode.RFT: "rft, running feet, running foot, running ft, रनिंग फुट",
        UnitCode.METRE: "metre, meter, metres, meters, mtr, मीटर",
        UnitCode.MM: "mm, एमएम, मिमी",
        UnitCode.LITRE: "litre, liter, litres, liters, ltr, लीटर, लिटर",
        UnitCode.NOS: "nos, nag, naag, piece, pieces, pcs, नग, पीस",
        UnitCode.TRIP: "trip, trips, khep, khepa, truck, trucks, tractor, trolley, dumper, "
        "gaadi, gadi, खेप, ट्रक, ट्रैक्टर, ट्रॅक्टर, ट्रॉली, गाडी, डंपर",
        UnitCode.PERSON: "mazdoor, majdoor, majoor, majur, labour, labor, labourer, labourers, "
        "labours, mistri, mistry, mason, masons, helper, helpers, kamgar, gavandi, worker, "
        "workers, aadmi, log, lok, carpenter, carpenters, sutar, मजदूर, मजूर, लेबर, मिस्त्री, "
        "हेल्पर, कामगार, गवंडी, आदमी, लोग, लोक, सुतार",
        UnitCode.DAY: "din, divas, day, days, दिन, दिवस",
        UnitCode.HOUR: "ghanta, ghante, taas, tas, hour, hours, घंटा, घंटे, तास",
    }
)
# Counted building elements: unit NOS, with the noun kept for task matching.
_COUNT_NOUNS = _lexicon(
    {
        "COLUMN": "column, columns, कॉलम",
        "BEAM": "beam, beams, बीम",
        "SLAB": "slab, slabs, स्लैब, स्लॅब",
        "FOOTING": "footing, footings, फुटिंग",
        "ROOM": "kamra, kamre, room, rooms, kholi, kholya, कमरा, कमरे, खोली, खोल्या, रूम",
    }
)
_MATERIALS = _lexicon(
    {
        "CEMENT": "cement, siment, simit, सीमेंट, सिमेंट",
        "CRUSHED_SAND": "crushed sand, crush sand, m sand, क्रश सैंड, क्रश सँड",
        "SAND": "sand, river sand, reti, ret, balu, baalu, valu, waalu, vaalu, रेती, रेत, बालू, वाळू",
        "AGGREGATE": "aggregate, aggregates, khadi, gitti, खडी, गिट्टी",
        "MURUM": "murum, moorum, muram, मुरुम, मुरूम",
        "SOIL": "soil, mitti, maati, मिट्टी, माती",
        "BRICK": "brick, bricks, eent, eente, int, vit, veet, vita, ईंट, ईंटें, ईट, वीट, विटा",
        "BLOCK": "block, blocks, ब्लॉक",
        "STEEL": "steel, sariya, saria, salai, tmt, rebar, सरिया, सळई, स्टील",
        "TILE": "tile, tiles, laadi, टाइल, टाइल्स, टाईल्स, लादी",
        "PAINT": "paint, rang, पेंट, रंग",
    }
)
_DISCRETE_MATERIALS = frozenset({"BRICK", "BLOCK", "TILE"})
_VOLUME_MATERIALS = frozenset({"SAND", "CRUSHED_SAND", "AGGREGATE", "MURUM", "SOIL"})
_AREA_MATERIALS = frozenset({"TILE", "PAINT"})
_WORK = _lexicon(
    {
        "AREA": "plaster, plastering, painting, flooring, tiling, waterproofing, shuttering, "
        "formwork, putty, प्लास्टर, पेंटिंग, फ्लोरिंग, पुट्टी, शटरिंग",
        "VOLUME": "excavation, khudai, khodkam, filling, bharai, bharav, concrete, pcc, rcc, "
        "खुदाई, खोदकाम, भराई, भराव, कंक्रीट, काँक्रीट",
    }
)

_LINKS = frozenset(
    canonical_text(w)
    for w in "ki ka ke wali wala wale vali vala vale chi cha che chya ची चा चे च्या की का के "
    "वाली वाला वाले of per each".split()
)
_PACK_BEFORE = frozenset({"of", "x", "×", "*", "(", "@"})
_RANGE_WORDS = frozenset(
    canonical_text(w) for w in "se te to ya or kimva kinva से ते या किंवा".split()
)
_HYPHENS = frozenset("-–—")
_MULTIPLY = frozenset({"x", "×", "*"})
_CLAUSE_WORDS = frozenset(canonical_text(w) for w in "aur and ani aani और आणि व".split())
_APPROX = frozenset(
    canonical_text(w)
    for w in "lagbhag karib kareeb andaje andaaz takriban sumare about around approx "
    "approximately लगभग करीब अंदाजे सुमारे तकरीबन".split()
)
_GIVE_STEMS = frozenset(
    canonical_text(w)
    for w in "rehne rahne jaane jane aane karne dene hone kar karwa likh de bhej rakh hata "
    "bata laga mangwa nikal chhod chod रहने जाने आने करने देने होने कर करवा लिख दे भेज रख "
    "हटा बता लगा मंगवा निकाल छोड".split()
)
_WITH_BEFORE = frozenset({"ke", "uske", "mere", "inke", "unke", "sabke", "apne", "iske"})
_BRASS_METAL_NOUNS = frozenset(
    {"valve", "valves", "fitting", "fittings", "tap", "taps", "nal", "pipe", "cock", "nozzle"}
)
_FILLERS = frozenset({"ji", "please", "जी"})

_NUMBERS = _build_numbers()


# --------------------------------------------------------------------------
# Tokeniser
# --------------------------------------------------------------------------

_LETTER = r"a-z\u00df-\u00f6\u00f8-\u024f\u0900-\u0963\u0970-\u097f"
_TOKEN = re.compile(
    rf"""
    (?P<other>\d{{1,4}}[/-]\d{{1,2}}[/-]\d{{1,4}}   # dates
        | \d{{1,2}}:\d{{2}}                          # clock times
        | \d+(?:st|nd|rd|th)\b)                      # ordinals
    | (?P<fraction>\d+/\d+)
    | (?P<number>\d{{1,3}}(?:,\d{{2,3}})*,\d{{3}}(?:\.\d+)?(?!\d) | \d+(?:\.\d+)?)
    | (?P<word>[{_LETTER}][{_LETTER}0-9]*)
    | (?P<punct>\S)
    """,
    re.VERBOSE,
)
_SPOKEN_FRACTIONS = {"1/2": "0.5", "1/4": "0.25", "3/4": "0.75"}


@dataclass(frozen=True, slots=True)
class _Token:
    text: str
    is_word: bool
    start: int
    end: int
    number: _Num | None = None
    is_digits: bool = False


def _tokenise(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    for match in _TOKEN.finditer(text):
        raw, start, end = match.group(), match.start(), match.end()
        kind = match.lastgroup
        if kind == "number":
            value = _Num(_Kind.CARDINAL, Decimal(raw.replace(",", "")))
            tokens.append(_Token(raw, False, start, end, value, is_digits=True))
        elif kind == "fraction":
            spoken = _SPOKEN_FRACTIONS.get(raw)
            entry = _Num(_Kind.FRACTION, Decimal(spoken)) if spoken else None
            tokens.append(_Token(raw, False, start, end, entry, is_digits=bool(spoken)))
        elif kind == "word":
            tokens.extend(_word_tokens(raw, start, end))
        else:
            tokens.append(_Token(raw, False, start, end))
    return tokens


def _word_tokens(raw: str, start: int, end: int) -> Iterable[_Token]:
    """Split fused Marathi hundreds (``donshe``) into digit word + hundred."""
    for suffix in _SHE:
        stem = raw.removesuffix(suffix)
        if stem != raw and stem in _SHE_STEMS:
            cut = start + len(stem)
            digit = Decimal(_SHE_STEMS[stem])
            kind = _Kind.CARDINAL if digit == int(digit) else _Kind.FRACTION
            return (
                _Token(stem, True, start, cut, _Num(kind, digit)),
                _Token(suffix, True, cut, end),
            )
    return (_Token(raw, True, start, end, _NUMBERS.get(raw)),)


# --------------------------------------------------------------------------
# Number phrases
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Phrase:
    start: int
    end: int
    values: tuple[Decimal, ...]
    issue: IssueCode | None = None


@dataclass(slots=True)
class _Item:
    """A quantity under construction; positions are token indexes."""

    start: int
    end: int
    value: Decimal | None
    unit: UnitCode | None
    noun: str | None = None
    material: str | None = None
    candidates: tuple[Decimal, ...] = ()
    pack: Decimal | None = None
    pack_issue: IssueCode | None = None
    number_issue: IssueCode | None = None
    pack_or_total: bool = False
    absorbed: bool = False


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = _tokenise(text)
        self.blocked: set[int] = set()
        self.items: list[_Item] = []
        self.bare: list[Decimal] = []
        self.issues: list[NumberIssue] = []

    # -- token helpers ------------------------------------------------------

    def word(self, index: int) -> str:
        return self.tokens[index].text if 0 <= index < len(self.tokens) else ""

    def num(self, index: int) -> _Num | None:
        if not 0 <= index < len(self.tokens) or index in self.blocked:
            return None
        return self.tokens[index].number

    def lookup(self, table: Mapping[str, str], index: int) -> tuple[str, int] | None:
        """Match two words before one, so "crushed sand" beats "sand"."""
        if not 0 <= index < len(self.tokens):
            return None
        pair = f"{self.word(index)} {self.word(index + 1)}"
        if pair in table:
            return table[pair], index + 2
        code = table.get(self.word(index))
        return (code, index + 1) if code else None

    def unit_at(self, index: int) -> tuple[UnitCode, str | None, int] | None:
        if self.word(index) in _HYPHENS:
            index += 1
        if found := self.lookup(_UNITS, index):
            unit = UnitCode(found[0])
            if unit is UnitCode.BRASS and self.word(found[1]) in _BRASS_METAL_NOUNS:
                return None
            noun = self.word(index).upper() if unit is UnitCode.PERSON else None
            return unit, noun, found[1]
        if found := self.lookup(_COUNT_NOUNS, index):
            return UnitCode.NOS, found[0], found[1]
        return None

    def slice(self, start: int, end: int) -> str:
        return self.text[self.tokens[start].start : self.tokens[end - 1].end]

    # -- grammar ------------------------------------------------------------

    def multiplier(self, index: int, coefficient: Decimal | None) -> Decimal | None:
        if (entry := self.num(index)) and entry.kind is _Kind.MULTIPLIER:
            return entry.value
        if self.word(index) in _SHE and coefficient is not None and 1 <= coefficient < 10:
            return _HUNDRED
        return None

    def coefficient(self, index: int) -> tuple[Decimal | None, int, set[int]] | None:
        """Return (value, next index, prefix-bound tokens); value None if unfinished."""
        entry = self.num(index)
        if entry is None:
            return None
        if entry.kind is _Kind.MULTIPLIER:
            return Decimal(1), index, set()
        if entry.kind is _Kind.PREFIX:
            following = self.num(index + 1)
            if (
                following
                and following.kind is _Kind.CARDINAL
                and following.value == int(following.value)
                and 1 <= following.value < 100
            ):
                return following.value + entry.value, index + 2, {index + 1}
            if entry.value == _HALF_PREFIX:
                return None, index + 1, set()
            return Decimal(1) + entry.value, index + 1, set()
        value, end = entry.value, index + 1
        if entry.kind is _Kind.FRACTION:
            return value, end, set()
        nxt = self.num(end)
        if entry.english and value >= 20 and value % 10 == 0:
            joiner = end + 1 if self.word(end) in _HYPHENS else end
            ones = self.num(joiner)
            if ones and ones.english and ones.kind is _Kind.CARDINAL and 1 <= ones.value <= 9:
                value, end = value + ones.value, joiner + 1
                nxt = self.num(end)
        digits = self.tokens[index].is_digits
        if digits and nxt and nxt.kind is _Kind.FRACTION and self.tokens[end].is_digits:
            return value + nxt.value, end + 1, set()
        half_at = end
        if self.word(half_at) == "and":
            half_at += 1
            if self.word(half_at) == "a":
                half_at += 1
            if self.word(half_at) == "half":
                return value + Decimal("0.5"), half_at + 1, set()
        return value, end, set()

    def group(self, index: int) -> tuple[Decimal | None, int, set[int]] | None:
        """One spoken number, such as ``ek hazaar do sau pachas``."""
        total, ceiling, bound = Decimal(0), None, set[int]()
        cursor = index
        while True:
            at = cursor
            if ceiling is not None and self.word(at) == "and":
                follower = self.num(at + 1)
                if not follower or not (follower.english or self.tokens[at + 1].is_digits):
                    break
                at += 1
            part = self.coefficient(at)
            if part is None:
                break
            value, after, part_bound = part
            if value is None:
                return (None, after, bound) if ceiling is None else (total, cursor, bound)
            scale = self.multiplier(after, None if after == at else value)
            amount = value * scale if scale else value
            if ceiling is not None and amount >= ceiling:
                break
            total += amount
            bound |= part_bound
            cursor = after + 1 if scale else after
            if not scale:
                break
            ceiling = scale
        return (total, cursor, bound) if cursor > index else None

    def raw_phrase(self, index: int) -> tuple[_Phrase, set[int]] | None:
        """Consecutive numbers; more than one means a range or a dictated list."""
        first = self.group(index)
        if first is None:
            return None
        value, end, bound = first
        if value is None:
            return _Phrase(index, end, (), IssueCode.INCOMPLETE_NUMBER), bound
        values = [value]
        while True:
            joiner = self.word(end)
            at = end + 1 if joiner in _HYPHENS or joiner in _RANGE_WORDS else end
            following = self.group(at)
            if following is None or following[0] is None:
                break
            values.append(following[0])
            end = following[1]
            bound |= following[2]
        issue = IssueCode.AMBIGUOUS_NUMBER if len(values) > 1 else None
        return _Phrase(index, end, tuple(values), issue), bound

    def phrase(self, index: int) -> _Phrase | None:
        """Apply the guards for words that are only sometimes numbers."""
        while True:
            entry = self.num(index)
            if entry is None:
                return None
            word, before = self.word(index), self.word(index - 1)
            if word in {"saath", "sath"} and before in _WITH_BEFORE:
                self.blocked.add(index)
                return None
            if word == "tin" and self.word(index + 1) in {"sheet", "sheets", "patra", "patre"}:
                self.blocked.add(index)
                return None
            is_two = word in {"do", "दो"}
            if is_two and before in _GIVE_STEMS:
                nxt = self.num(index + 1)
                if nxt and nxt.kind is not _Kind.MULTIPLIER:
                    self.blocked.add(index)  # "likh do 40 bori"
                    return None

            parsed = self.raw_phrase(index)
            if parsed is None:
                return None
            phrase, bound = parsed
            unit = self.unit_at(phrase.end)
            material = self.lookup(_MATERIALS, phrase.end)
            # Bricks and tiles are counted directly, so they anchor like a unit.
            before_unit = unit is not None or bool(material and material[0] in _DISCRETE_MATERIALS)
            anchored = before_unit or material is not None
            last = phrase.end - 1

            if self.word(last) == "hajar" and unit and unit[0] is UnitCode.PERSON:
                self.blocked.add(last)  # "10 hajar mazdoor": present, not thousand
                continue
            if is_two and before in _GIVE_STEMS and anchored:
                # "bhej do bori": "send two bags" or "send the bags"
                rest = tuple(v / 2 for v in phrase.values if v >= 100)
                return _Phrase(index, phrase.end, phrase.values + rest, IssueCode.AMBIGUOUS_NUMBER)

            loose = [
                at
                for at in range(index, phrase.end)
                if at not in bound and (n := self.num(at)) and n.guard is not _Guard.NONE
            ]
            unmet = [
                at
                for at in loose
                if not (
                    before_unit if (n := self.num(at)) and n.guard is _Guard.UNIT_ONLY else anchored
                )
            ]
            if index in loose and len(phrase.values) > 1:
                first = self.num(index)
                if first and first.guard is _Guard.UNIT_ONLY:
                    self.blocked.add(index)  # "we did 40 bags"
                    return None
            if not unmet:
                return self.reject_minus(phrase)
            if last in unmet:
                self.blocked.add(last)  # "pachas do": fifty, give
                if last == index:
                    return None
                continue
            return _Phrase(index, phrase.end, phrase.values, IssueCode.AMBIGUOUS_NUMBER)

    def reject_minus(self, phrase: _Phrase) -> _Phrase:
        """A glued minus sign is never dropped: "-5 bori" is not five bags."""
        first, sign = self.tokens[phrase.start], phrase.start - 1
        if first.is_digits and self.word(sign) in _HYPHENS and self.tokens[sign].end == first.start:
            return _Phrase(phrase.start, phrase.end, phrase.values, IssueCode.AMBIGUOUS_NUMBER)
        return phrase

    # -- quantities ---------------------------------------------------------

    def collect(self) -> None:
        index = 0
        while index < len(self.tokens):
            if self.num(index) is None:
                index += 1
                continue
            phrase = self.phrase(index)
            if phrase is None:
                index += 1
                continue
            index = self.add_phrase(phrase)

    def add_phrase(self, phrase: _Phrase) -> int:
        value = phrase.values[0] if phrase.issue is None else None
        candidates = phrase.values if phrase.issue else ()
        item = _Item(
            phrase.start, phrase.end, value, None, candidates=candidates, number_issue=phrase.issue
        )
        after = phrase.end
        if self.word(after) == "hajar":  # "10 hajar mazdoor": ten workers present
            present = self.unit_at(after + 1)
            if present and present[0] is UnitCode.PERSON:
                after += 1
        if found := self.unit_at(after):
            item.unit, item.noun, item.end = found
        elif material := self.lookup(_MATERIALS, phrase.end):
            item.material, item.end = material
            container = self.unit_at(item.end)
            if container and container[0] is UnitCode.BAG:
                item.unit, item.end = container[0], container[2]
            elif item.material in _DISCRETE_MATERIALS:
                item.unit = UnitCode.NOS
        elif phrase.issue:
            self.issues.append(
                NumberIssue(
                    code=phrase.issue,
                    text=self.slice(phrase.start, phrase.end),
                    candidates=candidates,
                )
            )
            return phrase.end
        elif self.word(phrase.end) in _MULTIPLY and self.num(phrase.end + 1):
            self.items.append(item)  # "100 x 50 kg": resolved by link_packs
            return phrase.end
        else:
            assert value is not None
            self.bare.append(value)
            return phrase.end
        self.items.append(item)
        return item.end

    def skip(self, index: int, words: Iterable[str], *, materials: bool = False) -> int:
        while True:
            if self.word(index) and self.word(index) in words:
                index += 1
            elif materials and (found := self.lookup(_MATERIALS, index)):
                index = found[1]
            else:
                return index

    def material_between(self, start: int, end: int) -> str | None:
        for index in range(start, end):
            if found := self.lookup(_MATERIALS, index):
                return found[0]
        return None

    def link_packs(self) -> None:
        """Join a weight to the bag it describes: "40 kg ki bori", "100 bags of 50 kg"."""
        starts = {item.start: item for item in self.items}
        for item in list(self.items):
            if item.unit is not UnitCode.KG or item.absorbed:
                continue
            self._link_weight_then_bag(item, starts)
        for item in self.items:
            if item.unit is UnitCode.BAG and not item.absorbed and item.pack is None:
                self._link_bag_then_weight(item, starts)
        for item in self.items:  # an "N x" that never met its bag
            if item.unit is None and item.material is None and not item.absorbed:
                item.absorbed = True
                if item.value is not None:
                    self.bare.append(item.value)
        self.items = [item for item in self.items if not item.absorbed]

    def _link_weight_then_bag(self, weight: _Item, starts: Mapping[int, _Item]) -> None:
        next_at = self.skip(weight.end, _LINKS | _MULTIPLY, materials=True)
        numbered = starts.get(next_at)
        if (
            numbered
            and numbered.unit is UnitCode.BAG
            and self.word(next_at - 1) in _LINKS | _MULTIPLY
            and weight.value is not None
        ):
            self._set_pack(numbered, weight.value)
            numbered.material = numbered.material or self.material_between(weight.end, next_at)
            numbered.start = weight.start
            weight.absorbed = True
            return
        at = self.skip(weight.end, _LINKS, materials=True)
        container = self.unit_at(at)
        if container is None or container[0] is not UnitCode.BAG:
            return
        weight.material = self.material_between(weight.end, at)
        size, weight.value = weight.value, None
        weight.unit, weight.end = UnitCode.BAG, container[2]
        if size is not None:
            self._set_pack(weight, size)
            before = weight.start - 1
            multiplied = next(
                (i for i in self.items if i.end == before and i.unit is None and not i.material),
                None,
            )
            if self.word(before) in _MULTIPLY and multiplied:
                weight.value, weight.start = multiplied.value, multiplied.start
                multiplied.absorbed = True
        elif len(weight.candidates) == 2:
            count, pack = weight.candidates
            guarded = (n := self.num(weight.start)) and n.guard is not _Guard.NONE
            if count == int(count) and 1 <= count < 10 and 20 <= pack <= 50 and not guarded:
                # "ek 40 kilo ki bori" cannot be the range 1 to 40.
                weight.value, weight.candidates, weight.number_issue = count, (), None
                self._set_pack(weight, pack)

    def _link_bag_then_weight(self, bag: _Item, starts: Mapping[int, _Item]) -> None:
        at = self.skip(bag.end, _LINKS | _PACK_BEFORE, materials=True)
        weight = starts.get(at)
        if weight is None or weight.unit is not UnitCode.KG or weight.absorbed:
            return
        said_before = self.word(at - 1) in _PACK_BEFORE
        said_after = self.word(weight.end) in _LINKS
        # "100 bori 50 kg" alone might be a total, so it stays unresolved.
        if (said_before or said_after) and weight.value is not None:
            self._set_pack(bag, weight.value)
            bag.material = bag.material or self.material_between(bag.end, at)
            bag.end = weight.end
            weight.absorbed = True
        else:
            weight.pack_or_total = True

    @staticmethod
    def _set_pack(item: _Item, size: Decimal) -> None:
        if 0 < size <= MAX_PACK_KG:
            item.pack = size
        else:
            item.pack_issue = IssueCode.PACK_SIZE_IMPLAUSIBLE

    def assign_materials(self) -> tuple[tuple[str, ...], set[int]]:
        """Attach materials clause by clause; report the item starts left ambiguous."""
        inside = {i for item in self.items for i in range(item.start, item.end)}
        mentions: list[tuple[int, str]] = []
        seen: dict[str, None] = {}
        index = 0
        while index < len(self.tokens):
            if found := self.lookup(_MATERIALS, index):
                seen.setdefault(found[0])
                if index not in inside:
                    mentions.append((index, found[0]))
                index = found[1]
            else:
                index += 1
        breaks = [
            i
            for i, token in enumerate(self.tokens)
            if i not in inside
            and (
                token.text in _CLAUSE_WORDS
                or (not token.is_word and token.number is None and token.text not in _HYPHENS)
            )
        ]
        ambiguous: set[int] = set()
        bounds = [-1, *breaks, len(self.tokens)]
        for low, high in zip(bounds, bounds[1:], strict=False):
            wanting = [
                item
                for item in self.items
                if low < item.start < high
                and item.material is None
                and item.noun is None
                and item.unit not in {UnitCode.MM, UnitCode.DAY, UnitCode.HOUR, UnitCode.PERSON}
            ]
            nearby = [m for m in mentions if low < m[0] < high]
            if not wanting or not nearby:
                continue
            order = sorted(
                [(i.start, "Q") for i in wanting] + [(position, "M") for position, _ in nearby]
            )
            shape = "".join(kind for _, kind in order)
            if len(wanting) == len(nearby) and shape in {"QM" * len(nearby), "MQ" * len(nearby)}:
                for item, (_, material) in zip(wanting, nearby, strict=True):
                    item.material = material
            else:
                ambiguous |= {item.start for item in wanting}
        return tuple(seen), ambiguous

    def run(self) -> NormalisedUtterance:
        self.collect()
        self.link_packs()
        self._report_lone_guarded_word()
        materials, ambiguous = self.assign_materials()
        work = {_WORK[t.text] for t in self.tokens if t.text in _WORK}
        quantities = tuple(
            self._finish(item, item.start in ambiguous, work)
            for item in sorted(self.items, key=lambda i: i.start)
        )
        return NormalisedUtterance(
            text=self.text,
            quantities=quantities,
            bare_numbers=tuple(self.bare),
            materials=materials,
            issues=tuple(self.issues),
        )

    def _report_lone_guarded_word(self) -> None:
        """A reply of just "do" is worth asking about, not worth ignoring."""
        content = [t for t in self.tokens if t.is_word and t.text not in _FILLERS]
        if len(content) != 1 or self.items or self.bare or self.issues:
            return
        entry = content[0].number
        if entry and entry.guard is not _Guard.NONE:
            self.issues.append(
                NumberIssue(
                    code=IssueCode.AMBIGUOUS_NUMBER,
                    text=content[0].text,
                    candidates=(entry.value,),
                )
            )

    def _finish(self, item: _Item, material_ambiguous: bool, work: set[str]) -> Quantity:
        issues: list[IssueCode] = []
        basis: BrassBasis | None = None
        if item.number_issue:
            issues.append(item.number_issue)
        elif item.value is None:
            issues.append(IssueCode.COUNT_MISSING)
        if item.unit is None:
            issues.append(IssueCode.UNIT_REQUIRED)
        if item.unit is UnitCode.BAG and item.pack is None:
            issues.append(item.pack_issue or IssueCode.PACK_SIZE_REQUIRED)
        if item.pack_or_total:
            issues.append(IssueCode.PACK_OR_TOTAL)
        if item.unit is UnitCode.BRASS:
            basis = resolve_brass(material=item.material, work_kinds=work)
            if basis is None:
                issues.append(IssueCode.BRASS_CONTEXT_REQUIRED)
        if material_ambiguous:
            issues.append(IssueCode.MATERIAL_AMBIGUOUS)
        return Quantity(
            text=self.slice(item.start, item.end),
            value=item.value,
            unit=item.unit,
            noun=item.noun,
            material=item.material,
            pack_size=item.pack,
            pack_unit=UnitCode.KG if item.pack is not None else None,
            brass_basis=basis,
            approximate=self.word(item.start - 1) in _APPROX,
            candidates=item.candidates,
            issues=tuple(issues),
        )


def resolve_brass(*, material: str | None, work_kinds: Iterable[str] = ()) -> BrassBasis | None:
    """Decide what a brass measures, or return ``None`` when the caller must ask.

    A named material settles it. Otherwise all mentioned work must agree.
    Brickwork is deliberately unmapped: sites bill it by volume or by area.
    """
    if material in _VOLUME_MATERIALS:
        return BrassBasis.CFT
    if material in _AREA_MATERIALS:
        return BrassBasis.SQFT
    if material is not None:
        return None
    kinds = set(work_kinds)
    if kinds == {"VOLUME"}:
        return BrassBasis.CFT
    if kinds == {"AREA"}:
        return BrassBasis.SQFT
    return None


def find_unit(text: str) -> UnitCode | None:
    """The single unit named in a short answer such as "kilo"; None if not one."""
    parser = _Parser(canonical_text(text))
    found = {hit[0] for i in range(len(parser.tokens)) if (hit := parser.unit_at(i))}
    return found.pop() if len(found) == 1 else None


def normalise(text: str) -> NormalisedUtterance:
    """Extract quantities from one short transcribed turn."""
    if len(text) > MAX_INPUT_CHARS:
        raise ValueError(f"utterance exceeds {MAX_INPUT_CHARS} characters")
    return _Parser(canonical_text(text)).run()
