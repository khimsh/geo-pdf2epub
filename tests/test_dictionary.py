"""A dictionary's letters and sections as chapters (Papaskiri's "სიტყვის სკივრი")."""

from __future__ import annotations

from geo_pdf2epub.dictionary import letter_lines
from geo_pdf2epub.models import RawLine
from geo_pdf2epub.pipeline import convert_lines

LEFT, RIGHT = 144.0, 456.0
LETTERS = "აბგდევზთიკლმ"


def row(page: int, y: float, text: str, x0: float = LEFT, x1: float = RIGHT) -> RawLine:
    return RawLine(page=page, text=text, x0=x0, y0=y, x1=x1, y1=y + 11, font_size=11.0, font="f")


def centered(page: int, y: float, text: str) -> RawLine:
    half = 3.0 * len(text)
    return row(page, y, text, 300 - half, 300 + half)


def entries(page: int, y: float, n: int = 6) -> list[RawLine]:
    out: list[RawLine] = []
    for k in range(n):
        out += [row(page, y + 40 * k, "სიტყვა (სიტყვისა) – განმარტება გრძელდება"),
                row(page, y + 40 * k + 14, "შემდეგ სტრიქონზე და მთავრდება.", x0=171, x1=380)]
    return out


def book(letters: str = LETTERS) -> list[RawLine]:
    lines = [centered(0, 58, "განმარტებითი ლექსიკონი")]
    for page, letter in enumerate(letters):
        lines += [centered(page, 82, letter), *entries(page, 110)]
    end = len(letters)
    return [
        *lines,
        centered(end, 58, "პოლიტიკური იდეოლოგიები"),
        centered(end, 70, "(ტერმინთა განმარტებანი)"),
        *entries(end, 110),
        centered(end, 400, "ლიტერატურა"),
        *entries(end, 430, 2),
        centered(end + 1, 58, "შინაარსი"),
        row(end + 1, 104, "1. განმარტებითი ლექსიკონი...............................1"),
        row(end + 1, 122, "2. პოლიტიკური იდეოლოგიები", x1=345),
        row(end + 1, 135, f"(ტერმინთა განმარტება)....................................{end + 1}"),
        row(end + 1, 150, f"3. ლიტერატურა.................................{end + 1}"),
    ]


def test_letters_nest_under_their_section() -> None:
    result = convert_lines(book(), title="წიგნი")
    assert [(c.level, c.title) for c in result.chapters] == [
        (1, "განმარტებითი ლექსიკონი"),
        *((2, letter) for letter in LETTERS),
        (1, "პოლიტიკური იდეოლოგიები (ტერმინთა განმარტებანი)"),
        (1, "ლიტერატურა"),
    ]


def test_without_printed_contents_letters_are_the_chapters() -> None:
    lines = [ln for ln in book() if ln.page < len(LETTERS)][1:]
    assert [(c.level, c.title) for c in convert_lines(lines, title="წიგნი").chapters] == [
        (1, letter) for letter in LETTERS
    ]


def test_letters_out_of_order_or_few_are_not_a_dictionary() -> None:
    assert letter_lines(book("მაგრადებულინო")) == ({}, [])  # decorated first letters
    assert letter_lines(book("აბგდ")) == ({}, [])


def test_letters_off_center_are_not_a_dictionary() -> None:
    lines = [row(p, 82, a, x0=LEFT, x1=150) for p, a in enumerate(LETTERS)]
    assert letter_lines([*lines, *entries(0, 110)]) == ({}, [])
