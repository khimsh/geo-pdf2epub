"""Spots on a page kept as printed: labels, signs and number lines."""

from __future__ import annotations

from geo_pdf2epub import images, loose
from geo_pdf2epub.models import Box, PageImage, RawLine

PAGE: Box = (0, 0, 500, 700)
WORDS = "ეს არის ჩვეულებრივი გრძელი სტრიქონი წიგნიდან"


def line(text: str, x: float, y: float, width: float, size: float = 10) -> RawLine:
    return RawLine(text=text, page=0, x0=x, y0=y, x1=x + width, y1=y + 12, font_size=size, font="f")


def spots(lines: list[RawLine], drawn: tuple[Box, ...] = (), taken: tuple[Box, ...] = ()) -> list[Box]:
    return loose.spots(lines, drawn, taken, PAGE, 13)


def test_scraps_standing_together_are_one_spot() -> None:
    lines = [line(WORDS, 50, 100, 300), line("A", 60, 150, 6), line("B", 100, 150, 6), line("C", 140, 160, 6)]
    assert spots(lines) == [(60, 150, 146, 172)]


def test_plain_text_and_numbered_items_have_no_spots() -> None:
    items = [ln for k in range(4) for ln in (line(f"{k + 1}.", 50, 100 + 14 * k, 8), line(WORDS, 62, 100 + 14 * k, 300))]
    assert spots(items) == []


def test_signs_drawn_between_the_words_keep_their_line() -> None:
    signs = ((90.0, 101.0, 100.0, 111.0), (120.0, 101.0, 130.0, 111.0))
    assert spots([line("თუ + = 90 მაშინ", 50, 100, 150)], signs) == [(50, 100, 200, 112)]


def test_a_number_line_is_kept_with_its_label() -> None:
    strokes = ((100.0, 150.0, 200.0, 150.0), (120.0, 148.0, 121.0, 152.0), (150.0, 148.0, 151.0, 152.0))
    assert spots([line(WORDS, 50, 100, 300), line("a", 118, 155, 5)], strokes) == [(100, 148, 200, 167)]


def test_an_arrow_in_large_type_is_no_title_but_a_heading_is() -> None:
    scraps = [line("A", 60, 150, 6), line("B", 100, 150, 6), line("C", 140, 150, 6)]
    assert spots([*scraps, line("↓", 80, 150, 6, size=14)])
    assert spots([*scraps, line("თავი მეორე", 80, 150, 50, size=14)]) == []


def test_what_is_in_a_picture_already_is_left_alone() -> None:
    scraps = [line("A", 60, 150, 6), line("B", 100, 150, 6), line("C", 140, 150, 6)]
    assert spots(scraps, taken=((50, 140, 200, 200),)) == []


def test_a_picture_takes_in_a_label_its_edge_cuts() -> None:
    assert loose.with_labels((50, 100, 200, 160), [line("C", 80, 155, 6)]) == (50, 100, 200, 167)
    assert loose.with_labels((50, 100, 200, 160), [line(WORDS, 80, 155, 200)]) == (50, 100, 200, 160)


def test_a_kept_spot_is_not_dropped_for_its_size() -> None:
    flat = PageImage(0, 100, 150, 200, 170, key=1, data=b"x")
    needed = PageImage(0, 100, 250, 200, 270, key=2, data=b"x", needed=True)
    assert images.select([flat, needed], [])[0] == [needed]


def test_short_listed_answers_stay_text() -> None:
    assert spots([line(f"{c}. {n};", 60, 150 + 14 * n, 30) for n, c in enumerate("აბგდ")]) == []


def test_small_labels_right_above_a_spot_belong_to_it() -> None:
    lines = [line(WORDS, 50, 100, 300), line("ადგილი", 90, 138, 30, size=7)]
    lines += [line("A", 60, 150, 6), line("B", 100, 150, 6), line("C", 140, 150, 6)]
    assert spots(lines) == [(60, 138, 146, 162)]


def test_degree_signs_and_drawn_letters_are_part_of_the_text() -> None:
    text = line("კუთხე 40 და 50 და 60 გრადუსია აქ", 50, 100, 300)
    assert spots([text, *(line("o", x, 98, 4, size=6) for x in (90, 120, 150))]) == []
    letters = tuple((100.0 + 7 * k, 102.0, 106.0 + 7 * k, 110.0 + 2 * (k % 2)) for k in range(6))
    assert spots([text], letters) == []


def test_contents_lines_stay_text() -> None:
    lines = [line("A", 60, 150, 6), line("B", 100, 150, 6), line("თავი ........ 5", 110, 150, 200), line("C", 320, 150, 6)]
    assert spots(lines) == []


def test_a_spot_does_not_run_into_a_table() -> None:
    scraps = [line("A", 60, 150, 6), line("B", 100, 150, 6), line("C", 140, 150, 6)]
    assert spots(scraps, taken=((130, 155, 300, 300),)) == []
