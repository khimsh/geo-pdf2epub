"""Fractions, roots, powers and written-out sums found on a page."""

from __future__ import annotations

import struct
from dataclasses import replace
from typing import Any

import pymupdf

from geo_pdf2epub import epub, extract, formulas, loose, paragraphs
from geo_pdf2epub.models import BOLD_OFF, BOLD_ON, Box, Chapter, Formula, Paragraph, ParagraphKind, RawLine, formula_char, read_out


def put(text: str, x: float, base: float, size: float = 10, words: bool = False) -> list[formulas.Glyph]:
    """Characters half their size wide, next to each other."""
    out = []
    for k, c in enumerate(text):
        x0 = x + 0.5 * size * k
        raw: dict[str, Any] = {"c": c, "bbox": (x0, base - 0.8 * size, x0 + 0.5 * size, base + 0.2 * size), "origin": (x0, base)}
        out.append(formulas.glyph(raw, c, size, words))
    return out


def found(glyphs: list[formulas.Glyph], bars: tuple[Box, ...] = (), roots: tuple[Box, ...] = ()) -> list[str]:
    return [formulas.reading(p) for p in formulas.find(glyphs, bars, roots)]


def test_a_fraction_takes_in_what_stands_beside_it_but_not_the_words() -> None:
    glyphs = [*put("თუ", 50, 100, words=True), *put("x=", 80, 100), *put("1", 93, 93), *put("2", 93, 107),
              *put(",", 99, 100), *put("მაშინ", 110, 100, words=True)]
    assert found(glyphs, ((92, 97, 99, 97.5),)) == ["x=1/2"]


def test_simple_mathematics_stays_text() -> None:
    assert found(put("x+y=3", 50, 100)) == []


def test_a_line_under_a_word_or_a_table_cell_is_no_fraction() -> None:
    glyphs = [*put("ზედა", 50, 93, words=True), *put("ქვედა", 50, 107, words=True)]
    assert found(glyphs, ((50, 97, 75, 97.5),)) == []
    assert found([*put("3", 50, 93), *put("6", 50, 107)], ((40, 97, 90, 97.5),)) == []


def test_powers_roots_and_tall_brackets_need_a_picture() -> None:
    assert found([*put("a", 50, 100), *put("2", 55, 96, size=7)]) == ["a2"]
    assert found(put("5", 60, 100), roots=((52, 90, 66, 102),)) == ["5"]
    assert len(found(put("⎝x", 50, 100))) == 1


def test_a_power_on_a_georgian_word_is_a_footnote_or_a_unit_and_stays() -> None:
    assert found([*put("სიტყვა", 50, 100, words=True), *put("2", 80, 96, size=7)]) == []


def test_a_written_out_sum_is_one_picture() -> None:
    glyphs = [*put("500", 60, 100), *put("−", 50, 106), *put("37", 65, 113)]
    assert len(parts := formulas.find(glyphs, [(50, 116, 76, 116.5)], [])) == 1
    assert len(parts[0].glyphs) == 6


def pdf() -> bytes:
    """Two pages with the same line, a fraction in its middle."""
    doc = pymupdf.open()
    for _ in range(2):
        page = doc.new_page(width=300, height=200)
        page.insert_text((40, 100), "where", fontsize=10)
        page.insert_text((80, 93), "1", fontsize=10)
        page.insert_text((80, 107), "2", fontsize=10)
        page.draw_line((78, 97), (88, 97), width=0.5)
        page.insert_text((110, 100), "\u10d0 end", fontsize=10)
    return bytes(doc.tobytes())


def test_the_line_is_whole_again_and_equal_formulas_are_one_picture() -> None:
    book: list[Formula] = []
    lines = extract.extract_lines(pdf(), found=book)
    assert len(book) == 2 and len(lines) == 2
    assert lines[0].text.startswith("where " + formula_char(0)) and lines[0].text.endswith("end")
    assert formula_char(1) in lines[1].text
    cut = extract.crop_formulas(pdf(), book)
    assert cut[0].data and cut[0].name == cut[1].name


def test_the_small_png_opens_with_its_shades() -> None:
    data = extract._small_png(bytes([0, 255, 119, 255, 0, 34]), 3, 2, 3)
    assert struct.unpack(">II", data[16:24]) == (3, 2)
    pix = pymupdf.Pixmap(data)
    assert list(pix.samples)[:: pix.n] == [0, 255, 119, 255, 0, 34]


def test_a_formula_in_the_epub_stands_on_the_line_and_can_be_read_out() -> None:
    f = Formula(0, (10, 80, 20, 110), 100, 10, "1/<2>", b"x")
    html = epub._with_formulas(f"<p>{formula_char(0)}</p>", [f])
    assert 'alt="1/&lt;2&gt;"' in html and "height: 3.06em; vertical-align: -1.03em" in html
    alone = Chapter("t", [Paragraph(f"{formula_char(0)};", 0, ParagraphKind.TEXT)])
    assert '<p class="formula">' in epub._chapter_html(alone, "", {})
    exercise = Chapter("t", [Paragraph(f"4.47. 1) {formula_char(0)};", 0, ParagraphKind.TEXT)])
    assert '<p class="maths">' in epub._chapter_html(exercise, "", {})
    assert read_out(f"ა{formula_char(0)}", [f]) == "ა 1/<2> "


def test_the_line_over_a_root_is_no_fraction_bar() -> None:
    glyphs = [*put("a+b", 60, 95), *put("x+2", 62, 110)]
    parts = formulas.find(glyphs, ((60, 99, 80, 99.4),), ((55, 99, 80, 112),))
    assert ["".join(sorted(g.c for g in p.glyphs)) for p in parts] == ["+2x"]


def test_a_large_bracket_does_not_move_the_line() -> None:
    glyphs = [*put("(", 50, 102, size=14), *put("a", 57, 100), *put("2", 62, 96, size=6)]
    part = formulas.find(glyphs, (), ())[0]
    assert (formulas.type_size(part), formulas.baseline(part, [])) == (10, 100)


def test_a_bracket_over_two_rows_stands_on_the_line_beside_it_with_its_words() -> None:
    bracket = [*put("\u23a7", 50, 92), *put("\u23a8", 50, 100), *put("\u23a9", 50, 108)]
    rows = [*put("m,", 57, 94), *put("თუ", 70, 94, words=True), *put("m+n+k-l=0", 57, 108)]
    label = put("1)", 30, 101, words=True)
    parts = formulas.find([*label, *bracket, *rows], (), ())
    assert len(parts) == 1 and all(g in parts[0].glyphs for g in rows)
    assert formulas.baseline(parts[0], label) == 101


def test_a_formula_a_little_off_its_line_stands_on_it() -> None:
    glyphs = [*put("a", 57, 98), *put("2", 62, 94, size=6)]
    part = formulas.find(glyphs, (), ())[0]
    assert formulas.baseline(part, put("1)", 40, 100)) == 100
    assert formulas.baseline(part, put("1)", 40, 110)) == 98


def test_a_power_that_starts_with_a_minus_belongs_to_its_number() -> None:
    glyphs = [*put("y=2", 50, 100), *put("−x", 66, 95.5, 7), *put("+4", 76, 100)]
    assert found(glyphs) == ["y=2−x+4"]


def test_a_formula_with_an_unknown_sign_is_a_picture_and_a_bullet_is_not() -> None:
    assert len(formulas.find(put("A\ue123B=C", 50, 100), [], [])) == 1
    assert not formulas.find(put("\uf0b6 A", 50, 100), [], [])


def test_lowered_digits_in_a_georgian_font_are_indexes_raised_ones_may_be_notes() -> None:
    lowered = [*put("8", 50, 100, words=True), *put("10", 55, 102, 7, words=True)]
    assert found(lowered) == ["810"]
    raised = [*put("8", 50, 100, words=True), *put("1", 55, 96, 7, words=True)]
    assert not found(raised)
    assert found([*put("⋅", 45, 100), *raised]) == ["⋅81"]


def test_a_lying_brace_takes_its_row_and_label() -> None:
    row = put("m+m", 50, 100)
    brace = put(formulas.LYING_BRACE * 3, 50, 107)
    label = put("nჯერ", 50, 114, 6, words=True)
    parts = formulas.find([*row, *brace, *label], [], [])
    assert len(parts) == 1 and len(parts[0].glyphs) == 10
    assert formulas.reading(parts[0]).split() == ["m+m", "(nჯერ)"]


def test_mathtype_signs_are_read() -> None:
    table = extract._table("ABCDEF+MT-Extra", {})
    assert table and [table[c] for c in "UImo"] == ["∪", "∩", "∓", "°"]


def test_a_diagram_drawn_in_one_go_is_kept_with_its_labels() -> None:
    def scrap(text: str, x: float, y: float) -> RawLine:
        return RawLine(text=text, page=0, x0=x, x1=x + 7, y0=y, y1=y + 10, font="F", font_size=10)

    circles = (100.0, 100.0, 160.0, 140.0)
    lines = [scrap("A", 110, 115), scrap("A∪B", 125, 88), scrap("x", 300, 115)]
    assert loose.figures(lines, [(circles, 12)], [circles], []) == [(100, 88, 160, 140)]
    assert loose.figures([], [(circles, 12)], [circles], []) == []  # an ornament


def test_rows_of_fractions_with_roots_stay_apart() -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    for x, y in ((60, 100), (60, 116)):  # a hook, then the long stroke with something else's hook
        page.draw_line((x, y - 3), (x + 2, y))
        shape = page.new_shape()
        shape.draw_polyline([(x + 2, y), (x + 4, y - 10), (x + 12, y - 10)])
        shape.finish(closePath=False)
        shape.commit()
    roots = extract._roots(page)
    assert [round(r[1]) for r in roots] == [90, 106] and all(r[0] < 61 for r in roots)
    # The second root's own line, under the first row, is no fraction bar.
    glyphs = [*put("5", 65, 100), *put("7", 65, 116)]
    lines = [(64.0, 90.0, 72.0, 90.4), (64.0, 106.0, 72.0, 106.4)]
    assert len(formulas.find(glyphs, lines, roots)) == 2


def test_a_system_stands_on_the_line_of_its_number() -> None:
    rows = [*put("⎧", 60, 94), *put("⎨", 60, 104), *put("⎩", 60, 114), *put("x=1", 68, 96), *put("y=2", 68, 112)]
    part = formulas.find(rows, [], [])[0]
    assert formulas.baseline(part, put("1)", 46, 109)) == 109


def test_a_sum_is_told_from_rows_of_fractions_by_its_sign() -> None:
    line = ((58.0, 102.0, 74.0, 102.4),)
    rows = [*put("22", 60, 88), *put("21", 60, 100), *put("17", 60, 113)]
    assert len(formulas.find([*rows, *put("-", 52, 94)], line, [])[0].glyphs) == 7  # a step of a long division
    # Beside the upper row it is that row's own: "-22", and under it a fraction.
    apart = formulas.find([*rows, *put("-", 54, 88)], line, [])
    assert [formulas.reading(p) for p in apart] == ["21/17"]


def test_a_root_sign_fills_the_bar_of_its_fraction() -> None:
    glyphs = [*put("a", 66, 97), *put("a", 68, 113)]
    bar = ((58.0, 101.0, 76.0, 101.4),)
    assert found(glyphs, bar) == []
    assert found(glyphs, bar, roots=((59, 103, 75, 114),)) == ["a/a"]


def typed(text: str, x: float, base: float, size: float = 10) -> list[formulas.Glyph]:
    """Characters in a Georgian text font."""
    return [replace(g, text=True) for g in put(text, x, base, size)]


def test_a_letter_takes_a_lowered_digit_of_the_text_font() -> None:
    beta, one = put("β", 60, 100), typed("1", 63, 102, size=7.5)
    assert found([*beta, *one]) == ["β1"]
    assert found([*beta, *typed("1", 63, 96, size=7.5)]) == []  # raised: a footnote's


def test_powers_of_units_and_degrees_stay_in_the_text() -> None:
    def lifted(before: str, sign: str, after: str = "") -> str:
        row = typed(before, 60, 100)
        up = put(sign, row[-1].x1 + 1, 95.5, size=7)
        rest = typed(after, up[-1].x1 + 2, 100)
        return "".join(c for c, _ in formulas._lifted([*row, *up, *rest]).values())

    assert lifted("200მ", "3") == "³"
    assert lifted("48სმ", "2") == "²"
    assert lifted("10", "6") == "⁶"
    assert lifted("60", "°") == "°"
    assert lifted("12", "30", "სთ") == "³⁰"
    assert lifted("სახლმ", "3") == ""  # a word's footnote
    assert lifted("1918", "3") == ""


def test_exercises_get_room_and_keep_their_numbers_beside_the_formula() -> None:
    f = Formula(0, (60.0, 90.0, 100.0, 112.0), 104.0, 10.0, "x")
    text = f"{BOLD_ON}8.21.{BOLD_OFF}1) {formula_char(0)} ; 2) x > 1"
    html = epub._chapter_html(Chapter("t", [Paragraph(text, 0, ParagraphKind.TEXT)]), "", {})
    assert '<p class="maths exercise"><b>8.21.</b> 1)' in html
    done = epub._with_formulas(f"1) {formula_char(0)} ; 2)", [f])
    assert done.startswith('<span class="item">1)\u00a0<img') and done.endswith("/>;</span> 2)")


def test_short_lines_with_items_are_no_verse() -> None:
    poem = Paragraph(f"1) {formula_char(0)};\n2) x > 1;", 0, ParagraphKind.POEM)
    assert [p.kind for p in paragraphs._without_false_verse([poem])] == [ParagraphKind.TEXT] * 2
    song = Paragraph("ერთი\nორი", 0, ParagraphKind.POEM)
    assert paragraphs._without_false_verse([song]) == [song]


def test_a_text_sign_inside_a_formula_is_not_repeated() -> None:
    row = [*put("y", 60, 100), *typed("=", 66, 100), *put("x", 72, 100), *put("2", 77, 95.5, size=6)]
    bar = (58.0, 106.0, 74.0, 106.4)
    parts = formulas.find([*row, *put("bbb", 59, 116)], [bar], [])
    assert sum(g.c == "=" for p in parts for g in p.glyphs) == 1
