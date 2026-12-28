"""Old typesetting: pre-Unicode fonts, overprinted bold, magazine page numbers,
mirrored margins (all from Wilde's "სალომე", 1920s magazine scan)."""

from __future__ import annotations

from geo_pdf2epub.clean import remove_page_furniture
from geo_pdf2epub.extract import drop_overprints
from geo_pdf2epub.legacy import table_for, to_unicode
from geo_pdf2epub.models import BOLD_OFF, BOLD_ON, RawLine
from geo_pdf2epub.paragraphs import align_mirrored_margins


def row(page: int, y: float, text: str, x0: float = 48, x1: float = 467, size: float = 10.3) -> RawLine:
    return RawLine(page=page, text=text, x0=x0, y0=y, x1=x1, y1=y + 10, font_size=size, font="f")


def test_kolkheti_text_becomes_unicode() -> None:
    assert to_unicode("ìïäëèå", "LIGGOJ+ZzzKolkhetiNormal") == "სალომე"
    assert to_unicode("¸åîëæå ïíüòðï", "KolkhetiBold") == "ჰეროდე ანტიპა"
    assert to_unicode("„øâòæò èíïàëþò“, ¹2", "Kolkheti") == "„შვიდი მნათობი“, №2"
    assert to_unicode("ìïäëèå", "TimesNewRomanPSMT") == "ìïäëèå"  # other fonts untouched
    assert table_for("AcadNusx") is not None and to_unicode("salome", "AcadNusx") == "სალომე"


def test_latin_key_fonts_become_unicode() -> None:
    assert to_unicode("ra aris Zala?", "ABCDEF+Kolhety-Normal-New") == "რა არის ძალა?"
    assert to_unicode("`teqnikuri universiteti~", "LitNusx") == "„ტექნიკური უნივერსიტეტი“"
    assert to_unicode("winasityvaoba", "GEODumbaNusx") == "წინასიტყვაობა"
    assert to_unicode("$24 (##18.3) XV-XVI", "AcadNusx") == "§24 (№№18.3) XV-XVI"
    assert to_unicode("Aaqedan normebiTYgan", "AcadNusx") == "აქედან ნორმებით გან"  # slips


def test_dumba_is_shifted_by_one() -> None:
    assert to_unicode("hfpnfusjvmj!qsphsftjb/", "DumbaNusx") == "გეომეტრიული პროგრესია."
    assert to_unicode(")$$2/9.2/29*;", "ABCDEF+DumbaNusx") == "(№№1.8-1.18):"
    assert to_unicode("hbotb{Swsfcb", "DumbaMtavr") == "განსაზღვრება"


def test_overprinted_line_is_kept_once_and_bold() -> None:
    header = "„შვიდი მნათობი“, №2"
    lines = [row(0, 45.6, header, x0=56.3), row(0, 45.6, header, x0=56.0), row(0, 45.4, header, x0=56.2),
             row(0, 77.4, "სალომე")]
    out = drop_overprints(lines)
    assert [ln.text for ln in out] == [f"{BOLD_ON}{header}{BOLD_OFF}", "სალომე"]
    assert out[0].bold


def test_page_number_a_bit_larger_than_text_is_dropped_when_it_counts_up() -> None:
    # Magazine pages 657, 658, ... set at 11pt over 10.3pt text.
    lines = []
    for page in range(5):
        lines.append(row(page, 43.9, str(657 + page), x0=459, x1=476, size=11.0))
        lines += [row(page, 77 + 13.4 * k, f"ტექსტი გვერდზე {page}, სტრიქონი {k}") for k in range(20)]
    kept, _ = remove_page_furniture(lines)
    assert not any(ln.text.isdigit() for ln in kept)


def test_slightly_larger_number_that_doesnt_count_up_is_kept() -> None:
    # "1", "2" as chapter numbers at page tops don't follow the page count.
    lines = []
    for page, number in enumerate(["1", "2", "3"]):
        lines.append(row(page * 7, 43.9, number, size=11.0))
        lines += [row(page * 7, 77 + 13.4 * k, f"ტექსტი {page} {k}") for k in range(20)]
    kept, _ = remove_page_furniture(lines)
    assert [ln.text for ln in kept if ln.text.isdigit()] == ["1", "2", "3"]


def test_mirrored_margins_are_aligned() -> None:
    lines = []
    for page in range(4):
        shift = 8.5 if page % 2 else 0.0
        lines += [row(page, 77 + 13.4 * k, "სტრიქონი", x0=48.2 + shift, x1=467.6 + shift) for k in range(30)]
    out = align_mirrored_margins(lines)
    assert {round(ln.x0, 1) for ln in out} == {48.2}


def test_same_left_shift_without_the_right_edge_is_not_mirroring() -> None:
    # Odd pages all indented (say, a poem section): the right edge stays put.
    lines = []
    for page in range(4):
        x0 = 65.0 if page % 2 else 48.0
        lines += [row(page, 77 + 13.4 * k, "სტრიქონი", x0=x0, x1=467) for k in range(30)]
    assert align_mirrored_margins(lines) == lines
