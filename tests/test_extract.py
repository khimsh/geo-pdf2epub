from __future__ import annotations

from syrupy.assertion import SnapshotAssertion

from geo_pdf2epub.extract import extract_lines, normalize_text, render_page_jpeg
from geo_pdf2epub.models import lines_from_json, lines_to_json


def test_lines_snapshot(sample_pdf: bytes, snapshot: SnapshotAssertion) -> None:
    # Positions depend on the font installed, so snapshot only text and size.
    lines = extract_lines(sample_pdf, pages=[1])
    assert [(line.text, line.font_size) for line in lines] == snapshot


def test_heading_is_larger_than_body(sample_pdf: bytes) -> None:
    lines = extract_lines(sample_pdf, pages=[1])
    by_text = {line.text: line for line in lines}
    heading = by_text["თავი პირველი"]
    body = by_text["ნელა წამოდგა."]
    assert heading.font_size > body.font_size


def test_lines_are_top_to_bottom(sample_pdf: bytes) -> None:
    lines = extract_lines(sample_pdf)
    keys = [(line.page, line.y0) for line in lines]
    assert keys == sorted(keys)


def test_normalize_text() -> None:
    assert normalize_text("ნელ­ნელა კი​") == "ნელ-ნელა კი"
    assert normalize_text("— არა – კი") == "— არა – კი"  # dashes untouched


def test_json_round_trip(sample_pdf: bytes) -> None:
    lines = extract_lines(sample_pdf)
    assert lines_from_json(lines_to_json(lines)) == lines


def test_cover_render(sample_pdf: bytes) -> None:
    jpeg = render_page_jpeg(sample_pdf, 0, width=400)
    assert jpeg[:3] == b"\xff\xd8\xff"  # JPEG magic bytes
