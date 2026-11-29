"""Chapters from the PDF's bookmarks."""

from __future__ import annotations

import pymupdf

from geo_pdf2epub.bookmarks import chapter_bookmarks, find_title_lines
from geo_pdf2epub.extract import pdf_bookmarks
from geo_pdf2epub.models import Bookmark, RawLine
from geo_pdf2epub.pipeline import convert_lines

LEFT, RIGHT, STEP = 36.0, 386.0, 16.2


def row(page: int, y: float, text: str, x0: float = LEFT, x1: float = RIGHT) -> RawLine:
    return RawLine(page=page, text=text, x0=x0, y0=y, x1=x1, y1=y + 11, font_size=11.0, font="f")


def body(page: int, start: float, n: int) -> list[RawLine]:
    lines = [row(page, start, "ტექსტი იწყება აქ და გრძელდება მთელ სიგანეზე,", x0=53)]
    lines += [row(page, start + STEP * k, "როგორც ჩვეულებრივ აბზაცში ხდება ხოლმე, ბოლომდე")
              for k in range(1, n - 1)]
    return lines + [row(page, start + STEP * (n - 1), "და მთავრდება.", x1=200)]


def plain_title_page(page: int, title: str) -> list[RawLine]:
    # A chapter title that looks like body text: same size, not bold, no "თავი".
    return [row(page, 37, title, x0=180, x1=240), *body(page, 37 + 3 * STEP, 20)]


BOOK = [*body(0, 37, 25), *plain_title_page(1, "ზღვა"), *body(2, 37, 25),
        *plain_title_page(3, "ქარი"), *body(4, 37, 25)]


def test_scene_marks_and_the_book_title_are_not_chapters() -> None:
    # Céline: the title, then a "* * *" bookmark for every scene.
    marks = [Bookmark(1, "სიკვდილი კრედიტით", 3), *(Bookmark(2, "* * *", p) for p in (6, 11, 21))]
    chosen, notes = chapter_bookmarks(marks, "სიკვდილი კრედიტით")
    assert chosen == []
    assert notes[0].decision == (
        'bookmarks: 0 used as chapters; 3 ignored: scene breaks ("* * *"); 1 ignored: the book\'s title'
    )


def test_chapter_level_is_the_top_level_with_two_entries() -> None:
    marks = [Bookmark(1, "ნაწილი პირველი", 0), Bookmark(2, "ზღვა", 1), Bookmark(2, "ქარი", 3)]
    chosen, _ = chapter_bookmarks(marks, None)
    assert [b.title for b in chosen] == ["ზღვა", "ქარი"]


def test_title_lines_are_found_on_their_pages() -> None:
    lines = [row(0, 37, "ტექსტი"), row(1, 37, "პირველი ნაწილის"), row(1, 53, "დასაწყისი"),
             row(2, 37, "ტექსტი")]
    marks = [Bookmark(1, "პირველი ნაწილის დასაწყისი", 1), Bookmark(1, "აქ არ არის", 2)]
    found, notes = find_title_lines(lines, marks)
    assert set(found) == {1}  # wrapped title: its first line
    assert [n.context for n in notes] == ["აქ არ არის"]


def test_bookmarks_find_chapters_that_look_like_body_text() -> None:
    without = convert_lines(BOOK, title="წიგნი")
    assert [ch.title for ch in without.chapters] == ["წიგნი"]
    marks = [Bookmark(1, "ზღვა", 1), Bookmark(1, "ქარი", 3)]
    result = convert_lines(BOOK, title="წიგნი", bookmarks=marks)
    assert [ch.title for ch in result.chapters] == ["წიგნი", "ზღვა", "ქარი"]


def test_pdf_bookmarks_are_read() -> None:
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page()
    doc.set_toc([[1, "თავი I", 1], [2, "* * *", 2], [1, "თავი II", 3]])
    assert pdf_bookmarks(doc.tobytes()) == [
        Bookmark(1, "თავი I", 0), Bookmark(2, "* * *", 1), Bookmark(1, "თავი II", 2)
    ]
