"""Text set in pre-Unicode Georgian fonts, translated to Unicode.

Before Unicode, Georgian books were set in fonts that draw Georgian
letters in place of Latin or Cyrillic ones. The page looks right, but the
PDF's text is those other letters: "ìïäëèå" for "სალომე". The font's name
tells which table it uses; spans in other fonts (Times New Roman digits,
punctuation) are left alone, and so are characters a table doesn't list.
"""

from __future__ import annotations

import re

# Kolkheti, ZzzKolkheti: Georgian letters on the Windows-1251 (Cyrillic) code
# points, read by PDFs as Latin-1. Worked out from Wilde's "სალომე" (2020).
_KOLKHETI = dict(
    zip(
        "àáâãäåæçèéêëìíîïðñòóôõö÷øùúûüýþÿ¸¡¹",
        "თქვგლედზმღკოსნრაპყიუფხჯჩშწცძტჟბჭჰი№",
        strict=True,
    )
)

# AcadNusx, AcadMtavr: Georgian letters on Latin keys, as on the Georgian
# keyboard. The usual table; not yet checked against a book.
_ACADNUSX = dict(
    zip(
        "abgdevzTiklmnopJrstufqRySCcZwWxjh",
        "აბგდევზთიკლმნოპჟრსტუფქღყშჩცძწჭხჯჰ",
        strict=True,
    )
)

# Font name (without the subset prefix "ABCDEF+") -> table.
_FONTS: list[tuple[re.Pattern[str], dict[str, str]]] = [
    (re.compile(r"kolkheti", re.IGNORECASE), _KOLKHETI),
    (re.compile(r"acad(nusx|mtavr)", re.IGNORECASE), _ACADNUSX),
]


def table_for(font: str) -> dict[str, str] | None:
    """The translation table for a font name, or None for a Unicode font."""
    return next((table for pattern, table in _FONTS if pattern.search(font)), None)


def to_unicode(text: str, font: str) -> str:
    table = table_for(font)
    return "".join(table.get(c, c) for c in text) if table else text
