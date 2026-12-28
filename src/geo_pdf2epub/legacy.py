"""Text set in pre-Unicode Georgian fonts, translated to Unicode.

Before Unicode, Georgian books were set in fonts that draw Georgian
letters in place of Latin or Cyrillic ones. The page looks right, but the
PDF's text is those other letters: "ìïäëèå" for "სალომე". `recognise` finds
the table a font uses from its text: the one that turns it into likely
Georgian. A font's name only decides when there is too little text to tell.
Other fonts (Times New Roman digits, punctuation) are left alone, and so are
characters a table doesn't list.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files

ALPHABET = "".join(map(chr, range(ord("ა"), ord("ჰ") + 1)))

# Kolkheti, ZzzKolkheti: Georgian letters on the Windows-1251 (Cyrillic) code
# points, read by PDFs as Latin-1. Worked out from Wilde's "სალომე" (2020).
_KOLKHETI = dict(
    zip(
        "àáâãäåæçèéêëìíîïðñòóôõö÷øùúûüýþÿ¸¡¹",
        "თქვგლედზმღკოსნრაპყიუფხჯჩშწცძტჟბჭჰი№",
        strict=True,
    )
)

# AcadNusx, LitNusx, Kolhety...: Georgian letters on Latin keys, as on the
# Georgian keyboard. Checked against Papaskiri's dictionary (2009), Topuria's
# mathematics and Bliadze's "ბუნება 4" (2018), signs included.
_ACADNUSX = dict(
    zip(
        "abgdevzTiklmnopJrstufqRySCcZwWxjh`~#$",
        "აბგდევზთიკლმნოპჟრსტუფქღყშჩცძწჭხჯჰ„“№§",
        strict=True,
    )
)
# Capitals with no Georgian letter are typing slips ("Aaqedan") that print as
# nothing, or for Y as a space. I, V and X do print: Roman numerals.
_ACADNUSX |= dict.fromkeys("ADEGMPU@", "") | {"Y": " "}

# DumbaNusx, DumbaMtavr: the same, but every character is one code further on
# ("nbhbmjUj!2/" is "magaliTi 1." is "მაგალითი 1.").
_DUMBA = {chr(c + 1): _ACADNUSX.get(chr(c), chr(c)) for c in range(ord(" "), ord("~") + 1)}

_TABLES = (_KOLKHETI, _ACADNUSX, _DUMBA)

# Font name (without the subset prefix "ABCDEF+") -> table, for fonts with too
# little text to recognise.
_FONTS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    (re.compile(r"kolkheti", re.IGNORECASE), _KOLKHETI),
    (re.compile(r"^dumba(nusx|mtavr)", re.IGNORECASE), _DUMBA),
    (re.compile(r"(acad|lit|geodumba)(nusx|mtavr)", re.IGNORECASE), _ACADNUSX),
    (re.compile(r"kolhety|geokaterina|enciklopediury", re.IGNORECASE), _ACADNUSX),
]


def table_for(font: str) -> dict[str, str] | None:
    """The translation table for a font name, judging by the name alone."""
    font = font.split("+", 1)[-1]
    return next((table for pattern, table in _FONTS if pattern.search(font)), None)


def to_unicode(text: str, font: str) -> str:
    table = table_for(font)
    return "".join(table.get(c, c) for c in text) if table else text


# Enough text to judge a font by; a caption or a formula is not.
_MIN_WORDS = 30
_MIN_PAIRS = 30
_WORD = re.compile(r"[^\W\d_]{3,}")
_GEORGIAN = re.compile(r"[ა-ჰ]+")
# Georgian typed on Latin keys has capitals inside words ("moZraoba"), or
# signs where the spaces should be ("eb!Uwjtfcfcj").
_ODD = re.compile(r"[a-z][A-Z][a-z]|[a-z]![A-Za-z]")
_MIN_ODD = 0.05  # per word; such Georgian has 0.2 or more, English almost none
_LINK = re.compile(r"\S*(?://|=)\S*")  # video codes have capitals anywhere
_ACCENTED = re.compile(r"[À-ÿ]")
_MIN_ACCENTED = 0.5  # of the letters; French has 0.04
# Average pair score (see letter_pairs.txt) of text in the right table: 1.0
# to 1.6 in the samples. In a wrong one -4 to -2, Latin words up to 0.7.
_LIKELY = 0.9
_UNLIKELY = 0.0


@dataclass(frozen=True, slots=True)
class OldFonts:
    """What `recognise` found in a book."""

    tables: dict[str, dict[str, str]] = field(default_factory=dict)  # font -> its table
    unknown: list[str] = field(default_factory=list)  # Georgian, but in no known table


@cache
def _pair_scores() -> dict[tuple[str, str], int]:
    """How likely one letter follows another in Georgian, from the samples
    (scripts/make_letter_pairs.py): log-likelihood ratios against chance."""
    rows = files(__package__).joinpath("letter_pairs.txt").read_text(encoding="utf-8").split()
    return {(a, b): int(rows[i][j]) - 6 for i, a in enumerate(ALPHABET) for j, b in enumerate(ALPHABET)}


def _likeness(text: str) -> float | None:
    """How much the text's Georgian words are like Georgian; None: too few.

    Each word counts once: a mathematics book repeats "sin" and "cos",
    which happen to make good Georgian syllables.
    """
    scores = _pair_scores()
    found = [scores[pair] for word in set(_GEORGIAN.findall(text)) for pair in zip(word, word[1:])]
    return sum(found) / len(found) if len(found) >= _MIN_PAIRS else None


def _odd(text: str, min_words: int = 1) -> bool:
    """Whether the text can't be ordinary Latin-letter text."""
    text = _LINK.sub(" ", text)
    words = _WORD.findall(text)
    if len(words) < min_words:
        return False
    letters = "".join(words)
    return (
        len(_ODD.findall(text)) >= _MIN_ODD * len(words)
        or len(_ACCENTED.findall(letters)) >= _MIN_ACCENTED * len(letters)
    )


def _recognised(font: str, text: str) -> dict[str, str] | None:
    """The font's table: the one its text makes sense in."""
    named = table_for(font)
    if not text.strip():
        return named
    letters = sum(c.isalpha() for c in text)
    if sum(map(len, _GEORGIAN.findall(text))) > 0.2 * letters:
        return None  # a Unicode font, whatever its name
    ranked = [
        (score, i)
        for i, table in enumerate(_TABLES)
        if (score := _likeness("".join(table.get(c, c) for c in text))) is not None
    ]
    if not ranked:
        return named
    best, i = max(ranked)
    if not _odd(text):  # Latin text, unless both the name and the letters say otherwise
        return named if best >= _LIKELY else None
    return _TABLES[i] if best >= _LIKELY else named if best > _UNLIKELY else None


def recognise(texts: Mapping[str, str]) -> OldFonts:
    """Which fonts are pre-Unicode Georgian, from each one's text."""
    found = OldFonts()
    for font, text in sorted(texts.items()):
        if table := _recognised(font, text):
            found.tables[font] = table
        elif not _GEORGIAN.search(text) and _odd(text, _MIN_WORDS):
            found.unknown.append(font)
    return found
