"""Pre-Unicode Georgian fonts, recognised by their text."""

from __future__ import annotations

from geo_pdf2epub.legacy import _ACADNUSX, _DUMBA, _KOLKHETI, recognise, table_for

GEORGIAN = (
    "მოძრაობას ვხვდებით ბუნებაში, ყოველდღიურ ცხოვრებაში: მოძრაობენ ადამიანები და ცხოველები, "
    "პლანეტები და ვარსკვლავები, ზღვის ტალღები და მდინარის წყალი, მანქანები. სხეულებს მოძრაობა "
    "შეუძლიათ ყველგან: ხმელეთზე, წყალში და ჰაერში. ზოგი სხეული სწრაფად მოძრაობს, ზოგი კი ნელა."
)
ENGLISH = (
    "The quick brown fox jumps over the lazy dog and runs into the forest near the old castle "
    "where nobody had lived for many years since the last king left his country forever and "
    "sailed across the ocean to find another kingdom for his daughters and their children"
)


def typed(table: dict[str, str], text: str = GEORGIAN) -> str:
    """Text as an old font's PDF has it."""
    keys = {v: k for k, v in table.items() if v and not (v == " " and k.isalpha())}
    return "".join(keys.get(c, c) for c in text)


def test_fonts_are_known_by_their_text_whatever_their_name() -> None:
    found = recognise({
        "Nameless-One": typed(_ACADNUSX), "Nameless-Two": typed(_DUMBA), "Nameless-Three": typed(_KOLKHETI),
    })
    assert found.tables == {
        "Nameless-One": _ACADNUSX, "Nameless-Two": _DUMBA, "Nameless-Three": _KOLKHETI,
    }
    assert found.unknown == []


def test_the_text_outranks_the_name() -> None:
    # A Unicode font by an old name; the shifted table under the plain one's name.
    found = recognise({"AcadNusx": GEORGIAN, "LitNusx": typed(_DUMBA), "KolhetyBold": ENGLISH})
    assert found.tables == {"LitNusx": _DUMBA}


def test_the_name_decides_when_there_is_little_text() -> None:
    assert recognise({"AcadMtavr": "Tavi"}).tables == {"AcadMtavr": _ACADNUSX}
    assert recognise({"Times": "Tavi"}).tables == {}


def test_other_languages_and_formulas_are_left_alone() -> None:
    french = "Élève très âgé déjà rentré à la forêt près du château où règne le silence. " * 5
    found = recognise({
        "A": ENGLISH, "B": french, "C": "sin cos tg ctg arcsin arccos log lim " * 40,
        "D": "PARNASSUS BOOKS, Bel Canto, XIV " * 20,
        "E": "https://www.youtube.com/watch?v=uoKo3DbfYZk watch?v=rfeVlNL7d9U ISBN Tbilisi " * 20,
    })
    assert found.tables == {} and found.unknown == []


def test_an_unknown_layout_is_reported() -> None:
    # Letters moved around inside the usual table: Georgian, but not readable.
    keys = [k for k in _ACADNUSX if k.islower()]
    other = _ACADNUSX | dict(zip(keys, [_ACADNUSX[k] for k in keys[7:] + keys[:7]]))
    found = recognise({"Strange": typed(other, GEORGIAN * 2)})
    assert found.tables == {} and found.unknown == ["Strange"]


def test_table_for_known_names() -> None:
    assert table_for("ABCDEF+AcadNusx") is _ACADNUSX and table_for("Sylfaen") is None


def test_a_named_font_with_a_little_plain_text_is_still_read() -> None:
    # No capitals inside words, so only the name and the letters tell.
    text = "kargi da cudi gramatika adamiani da cxoveli ambebi zRapari leqsi sityva wigni bavSvi"
    text = text.replace("R", "r").replace("S", "s")
    assert recognise({"KolhetyNewMT-Bold": text}).tables == {"KolhetyNewMT-Bold": _ACADNUSX}
    assert recognise({"Helvetica": text}).tables == {}
