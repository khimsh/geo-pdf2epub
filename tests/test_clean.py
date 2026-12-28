from __future__ import annotations

from geo_pdf2epub.clean import remove_page_furniture
from geo_pdf2epub.models import NoteKind, RawLine


def line(page: int, y: float, text: str, size: float = 12.0) -> RawLine:
    return RawLine(
        page=page, text=text, x0=36, y0=y, x1=380, y1=y + size, font_size=size, font="f"
    )


WORDS = "ზღვა ქარი ღამე მთა ტყე ქალაქი ქუჩა სახლი ფანჯარა კარი".split()


def body(page: int) -> list[RawLine]:
    # Lines differ in letters, not just digits (digits are ignored when
    # matching headers, so "გვერდი 1" and "გვერდი 2" would count as a repeat).
    return [
        line(page, 40 + 18 * k, f"{WORDS[page]} {WORDS[k]} და სხვა") for k in range(5)
    ]


def texts(lines: list[RawLine]) -> list[str]:
    return [ln.text for ln in lines]


def test_drops_repeated_footer() -> None:
    lines = [ln for p in range(4) for ln in [*body(p), line(p, 574, "მკითხველთა ლიგა", 8)]]
    kept, notes = remove_page_furniture(lines)
    assert "მკითხველთა ლიგა" not in texts(kept)
    assert len(kept) == 20
    assert len(notes) == 1
    assert notes[0].kind == NoteKind.HEADER_FOOTER
    assert notes[0].decision == "dropped bottom line from 4 pages (y≈574)"


def test_drops_header_with_page_number_and_separate_page_number() -> None:
    lines = [
        ln
        for p in range(4)
        for ln in [line(p, 20, f"{p + 7}  სიყვარული", 9), *body(p), line(p, 560, str(p + 7), 9)]
    ]
    kept, notes = remove_page_furniture(lines)
    assert len(kept) == 20
    assert {n.decision for n in notes} == {
        "dropped top line from 4 pages (y≈20)",
        "dropped 4 page numbers",
    }


def test_drops_lone_page_number_without_repeats() -> None:
    kept, notes = remove_page_furniture([*body(0), line(0, 560, "1", 9)])
    assert texts(kept) == texts(body(0))
    assert notes[0].decision == "dropped 1 page numbers"


def test_keeps_large_chapter_number() -> None:
    kept, _ = remove_page_furniture([line(0, 40, "IV", 20), *body(0)])
    assert "IV" in texts(kept)


def test_keeps_text_repeated_on_too_few_pages() -> None:
    lines = [ln for p in range(2) for ln in [line(p, 20, "ზღვის ხმა", 9), *body(p)]]
    kept, notes = remove_page_furniture(lines)
    assert texts(kept).count("ზღვის ხმა") == 2
    assert notes == []


def test_keeps_repeat_at_different_height() -> None:
    # Same text at the edge, but not at the same y: probably real text.
    lines = [
        ln for p in range(4) for ln in [*body(p), line(p, 300 + 60 * p, "— დიახ.")]
    ]
    kept, _ = remove_page_furniture(lines)
    assert texts(kept).count("— დიახ.") == 4


def test_drops_blank_lines() -> None:
    kept, notes = remove_page_furniture([*body(0), line(0, 500, "   ")])
    assert texts(kept) == texts(body(0))
    assert notes == []


def test_keeps_scene_break_at_top_of_many_pages() -> None:
    # Sections that each start on a new page with "* * *" (Céline).
    lines = [ln for p in range(4) for ln in [line(p, 30, "* * *"), *body(p)]]
    kept, notes = remove_page_furniture(lines)
    assert texts(kept).count("* * *") == 4
    assert notes == []


def test_drops_a_thumb_tab_but_not_other_text_in_the_margin() -> None:
    def tab(page: int, text: str) -> RawLine:
        return RawLine(page=page, text=text, x0=400, y0=35, x1=420, y1=65, font_size=30, font="f")

    lines = [ln for p in range(6) for ln in [tab(p, "5" if p % 2 else WORDS[p]), *body(p)]]
    kept, notes = remove_page_furniture(lines)
    assert "5" not in texts(kept)
    assert {WORDS[0], WORDS[2], WORDS[4]} <= set(texts(kept))
    assert "side margin (3x)" in notes[0].decision


def test_large_page_numbers_that_count_up_are_dropped() -> None:
    lines = [ln for p in range(5) for ln in [*body(p), line(p, 560, str(p + 7), 16)]]
    kept, _ = remove_page_furniture(lines)
    assert not any(t.isdigit() for t in texts(kept))
