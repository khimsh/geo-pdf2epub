"""Frames, tables and pictures told apart in a page's drawing."""

from __future__ import annotations

from geo_pdf2epub.models import Box, PageShapes, RawLine
from geo_pdf2epub.shapes import is_label, pictures, with_labels, without_decoration

PAGE: Box = (0, 0, 550, 780)


def line(text: str, x0: float, y0: float, x1: float, size: float = 11) -> RawLine:
    return RawLine(page=0, text=text, x0=x0, y0=y0, x1=x1, y1=y0 + size, font_size=size, font="f")


def found(placed: list[Box], lines: list[RawLine], framed: list[Box] | None = None) -> list[Box]:
    return pictures(placed, [], lines, PAGE, [], framed or [], 16)


def test_a_photograph_is_a_picture_and_touching_pieces_are_one() -> None:
    assert found([(100, 100, 200, 150), (100, 150, 200, 200)], []) == [(100, 100, 200, 200)]


def test_a_titles_plate_is_not_a_picture() -> None:
    plate: Box = (100, 100, 300, 130)
    assert found([plate], []) == [plate]
    assert found([plate], [line("სავარჯიშოები", 110, 105, 250, 18)]) == []


def test_a_map_with_a_name_in_large_type_is_a_picture() -> None:
    country: Box = (50, 200, 500, 600)
    assert found([country], [line("შავი ზღვა", 60, 400, 160, 18)]) == [country]


def test_a_label_on_a_frames_edge_is_not_a_picture() -> None:
    icon: Box = (40, 80, 160, 130)
    words = [line("ეს საინტერესოა", 70, 100, 150)]
    assert found([icon], words, [(50, 110, 300, 400)]) == []
    assert found([icon], words) == [icon]


def test_pictures_repeated_over_the_book_are_decoration() -> None:
    corner: Box = (0, 0, 120, 120)
    photo: Box = (100, 200, 400, 400)
    pages = {
        p: PageShapes(550, 780, pictures=(corner, (20, 300 + 50 * p, 60, 340 + 50 * p)) + ((photo,) if p == 1 else ()))
        for p in range(4)
    }
    assert [s.pictures for s in without_decoration(pages).values()] == [(), (photo,), (), ()]


def test_labels_reaching_into_a_picture_belong_to_it() -> None:
    drawing: Box = (100, 100, 300, 300)
    assert with_labels(drawing, [line("ფოთოლი", 280, 200, 340)]) == (100, 100, 340, 300)
    assert not is_label(line("1. დააკვირდი", 100, 100, 200))
    assert is_label(line("მ. უშბა", 100, 100, 110, size=2))
