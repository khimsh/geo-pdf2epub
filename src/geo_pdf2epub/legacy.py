"""Text set in pre-Unicode Georgian fonts, translated to Unicode.

Before Unicode, Georgian books were set in fonts that draw Georgian
letters in place of Latin or Cyrillic ones. The page looks right, but the
PDF's text is those other letters: "ìïäëèå" for "სალომე". The font's name
tells which table it uses; spans in other fonts (Times New Roman digits,
punctuation) are left alone, and so are characters a table doesn't list.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable

from .models import RawLine, plain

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

# Font name (without the subset prefix "ABCDEF+") -> table.
_FONTS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    (re.compile(r"kolkheti", re.IGNORECASE), _KOLKHETI),
    (re.compile(r"^dumba(nusx|mtavr)", re.IGNORECASE), _DUMBA),
    (re.compile(r"(acad|lit|geodumba)(nusx|mtavr)", re.IGNORECASE), _ACADNUSX),
    (re.compile(r"kolhety|geokaterina|enciklopediury", re.IGNORECASE), _ACADNUSX),
]


def table_for(font: str) -> dict[str, str] | None:
    """The translation table for a font name, or None for a Unicode font."""
    font = font.split("+", 1)[-1]
    return next((table for pattern, table in _FONTS if pattern.search(font)), None)


def to_unicode(text: str, font: str) -> str:
    table = table_for(font)
    return "".join(table.get(c, c) for c in text) if table else text


# Enough text to judge a font by; a caption or a formula is not.
_MIN_WORDS = 30
_WORD = re.compile(r"[^\W\d_]{3,}")
# Georgian typed on Latin keys has capitals inside words ("moZraoba"), or
# signs where the spaces should be ("eb!Uwjtfcfcj").
_ODD = re.compile(r"[a-z][A-Z][a-z]|[a-z]![A-Za-z]")
_MIN_ODD = 0.05  # per word; such Georgian has 0.2 or more, English almost none
_ACCENTED = re.compile(r"[À-ÿ]")
_MIN_ACCENTED = 0.5  # of the letters; French has 0.04


def _looks_georgian(text: str) -> bool:
    """Whether text without Georgian letters is Georgian in an old font."""
    words = _WORD.findall(text)
    if len(words) < _MIN_WORDS or re.search(r"[ა-ჰ]", text):
        return False
    letters = "".join(words)
    return (
        len(_ODD.findall(text)) >= _MIN_ODD * len(words)
        or len(_ACCENTED.findall(letters)) >= _MIN_ACCENTED * len(letters)
    )


def unknown_fonts(lines: Iterable[RawLine]) -> list[str]:
    """Fonts that seem to be pre-Unicode Georgian but have no table here."""
    texts: defaultdict[str, list[str]] = defaultdict(list)
    for line in lines:
        texts[line.font.split("+", 1)[-1]].append(plain(line.text))
    return sorted(
        font for font, parts in texts.items()
        if not table_for(font) and _looks_georgian("\n".join(parts))
    )
