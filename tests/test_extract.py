from __future__ import annotations

import re

import pytest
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
    import pymupdf

    jpeg = render_page_jpeg(sample_pdf, 0, longest=400)
    assert jpeg[:3] == b"\xff\xd8\xff"  # JPEG magic bytes
    pix = pymupdf.Pixmap(jpeg)
    assert max(pix.width, pix.height) == 400


def test_merge_pieces_of_one_justified_line() -> None:
    from geo_pdf2epub.extract import merge_split_lines
    from geo_pdf2epub.models import RawLine

    def piece(x0: float, x1: float, text: str, y: float = 456.0) -> RawLine:
        return RawLine(page=7, text=text, x0=x0, y0=y, x1=x1, y1=y + 13, font_size=12.0, font="f")

    pieces = [
        piece(28, 88, "გასკდნენ,"),
        piece(99, 174, "გაფრინდნენ"),
        piece(185, 244, "საკუთარი"),
        piece(256, 394, "გაზებით დატუმბულნი"),
        piece(28, 384, "მოუსავლეთში.", y=473.0),  # next line: not merged
    ]
    merged = merge_split_lines(pieces)
    assert [m.text for m in merged] == [
        "გასკდნენ, გაფრინდნენ საკუთარი გაზებით დატუმბულნი",
        "მოუსავლეთში.",
    ]
    assert (merged[0].x0, merged[0].x1) == (28, 394)


def test_far_apart_pieces_stay_separate() -> None:
    # Two columns on the same baseline: a gutter much wider than a word gap.
    from geo_pdf2epub.extract import merge_split_lines
    from geo_pdf2epub.models import RawLine

    left = RawLine(page=0, text="მარცხენა", x0=28, y0=100, x1=200, y1=113, font_size=12.0, font="f")
    right = RawLine(page=0, text="მარჯვენა", x0=260, y0=100, x1=420, y1=113, font_size=12.0, font="f")
    assert len(merge_split_lines([left, right])) == 2


def _cmap_entries(cmap: str) -> dict[int, int]:
    """Glyph -> Unicode from a ToUnicode CMap, written as ranges or single entries."""
    table: dict[int, int] = {}
    for block in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.S):
        for a, b, u in re.findall(r"<(\w+)>\s*<(\w+)>\s*<(\w+)>", block):
            for k in range(int(a, 16), int(b, 16) + 1):
                table[k] = int(u, 16) + k - int(a, 16)
    for block in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.S):
        for g, u in re.findall(r"<(\w+)>\s*<(\w+)>", block):
            table[int(g, 16)] = int(u, 16)
    return table


def _pdf_with_shifted_letters(text: str) -> bytes:
    """A PDF whose ToUnicode table names letters from ს on one too low.

    Like a real Shantaram PDF: the font draws "სამხრეთ", the PDF says
    "რამცრეთ"-ish, and ს and რ both read "რ". Works with whatever Georgian
    font the machine has, whichever way PyMuPDF writes its table.
    """
    import pymupdf

    from sample_pdf import find_font

    font = find_font()
    if font is None:
        pytest.skip("no Georgian font installed")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_font(fontname="geo", fontfile=str(font))
    page.insert_text((72, 72), text, fontname="geo", fontsize=12)
    for xref in range(1, doc.xref_length()):
        kind, value = doc.xref_get_key(xref, "ToUnicode")
        if kind != "xref":
            continue
        stream = int(value.split()[0])
        cmap = doc.xref_stream(stream).decode()
        table = _cmap_entries(cmap)
        shifted = {g: u - 1 if 0x10E1 <= u <= 0x10F0 else u for g, u in table.items()}
        assert shifted != table, "the font has Mkhedruli letters"
        entries = "\n".join(f"<{g:04x}> <{u:04x}>" for g, u in sorted(shifted.items()))
        head = cmap[: cmap.index("endcodespacerange") + len("endcodespacerange")]
        body = f"\n{len(shifted)} beginbfchar\n{entries}\nendbfchar\n"
        tail = "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
        doc.update_stream(stream, (head + body + tail).encode())
    return bytes(doc.tobytes())


def test_letters_come_from_the_font_when_the_pdf_names_them_wrongly() -> None:
    from collections import Counter

    import pymupdf

    # No hyphen: the test font has none (gid 0).
    pdf = _pdf_with_shifted_letters("სამხრეთ დასავლეთი და ხელი")
    with pymupdf.open(stream=pdf) as doc:
        assert "რამ" in doc[0].get_text()  # the PDF itself reads it wrong
    fixed: Counter[str] = Counter()
    [line] = extract_lines(pdf, fixed=fixed)
    assert line.text == "სამხრეთ დასავლეთი და ხელი"
    assert sum(fixed.values()) > 0
