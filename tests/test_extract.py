from __future__ import annotations

import re

import pytest
from syrupy.assertion import SnapshotAssertion

from geo_pdf2epub.extract import drop_hidden, extract_lines, normalize_text, render_page_jpeg
from geo_pdf2epub.models import RawLine, lines_from_json, lines_to_json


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


def _hex(text: str) -> str:
    return "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"


def _pdf_with_picture_title(pieces: list[tuple[str, bool]]) -> bytes:
    """A tagged PDF whose title is pictures, its words only in /ActualText.

    As Word saves a title with text effects: each piece is a picture in
    marked content with an MCID; the structure tree gives each its text,
    and a " " element marks a space after a piece (True). Body text below.
    """
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=420, height=595)
    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 2, 2), False)
    page.insert_image(pymupdf.Rect(0, 0, 2, 2), stream=pix.tobytes("png"))
    page.insert_text((36, 200), "Body text under the title.", fontname="helv", fontsize=12)
    page.clean_contents()
    image = page.get_images(full=True)[0][7]
    stream = doc.xref_stream(page.get_contents()[0]).decode("latin-1")
    font = re.search(r"/(\S+) 12 Tf", stream).group(1)  # type: ignore[union-attr]
    marked, x = [], 100.0
    for mcid, (text, _) in enumerate(pieces):
        width = 15.0 * len(text)
        marked.append(f"/Span <</MCID {mcid}>> BDC q {width} 0 0 20 {x} 300 cm /{image} Do Q EMC")
        x += width - 5  # pieces overlap, as Word's do
    body = f"BT /{font} 12 Tf 1 0 0 1 36 200 Tm (Body text under the title.) Tj ET"
    doc.update_stream(page.get_contents()[0], "\n".join([*marked, body]).encode())
    heading = doc.get_new_xref()
    kids = []
    for mcid, (text, spaced) in enumerate(pieces):
        for word, ids in [(text, f"[{mcid}]"), *([(" ", "[]")] if spaced else [])]:
            kid = doc.get_new_xref()
            doc.update_object(
                kid,
                f"<</Type/StructElem/S/Span/P {heading} 0 R/Pg {page.xref} 0 R"
                f"/ActualText {_hex(word)}/K {ids}>>",
            )
            kids.append(f"{kid} 0 R")
    doc.update_object(heading, f"<</Type/StructElem/S/H1/Pg {page.xref} 0 R/K [{' '.join(kids)}]>>")
    return bytes(doc.tobytes())


def test_title_drawn_as_pictures_is_read_from_actual_text() -> None:
    from geo_pdf2epub.models import PICTURE_FONT

    pdf = _pdf_with_picture_title([("მოგ", False), ("ზაურობების", True), ("კალათი", True)])
    lines = extract_lines(pdf)
    assert [ln.text for ln in lines] == ["მოგზაურობების კალათი", "Body text under the title."]
    title, body = lines
    assert title.font == PICTURE_FONT
    assert title.font_size > body.font_size
    assert title.y0 < body.y0


def test_picture_size_keeps_clear_of_real_sizes() -> None:
    from geo_pdf2epub.extract import own_size
    from geo_pdf2epub.models import PICTURE_FONT, RawLine

    def ln(size: float, font: str = "f") -> RawLine:
        return RawLine(page=0, text="ა", x0=0, y0=0, x1=1, y1=1, font_size=size, font=font)

    # Olive Kitteridge: titles guessed at 17.9pt, the dedication is 18pt.
    out = own_size([ln(12.0), ln(18.0), ln(17.9, PICTURE_FONT), ln(17.9, PICTURE_FONT)])
    pictured = {o.font_size for o in out if o.font == PICTURE_FONT}
    assert len(pictured) == 1 and abs(pictured.pop() - 18.0) >= 0.5


def test_a_title_printed_over_another_hides_it() -> None:
    old = RawLine(0, "1. თემის დასახელება", 65, 10, 262, 31, 17, "f")
    new = RawLine(0, "4. დამრგვალება", 65, 9.5, 230, 30, 17, "f")
    below = RawLine(0, "ჩვეულებრივი ტექსტი", 65, 60, 230, 72, 12, "f")
    assert drop_hidden([new, old, below], [12, 7, 13]) == [new, below]
    # Pieces of a formula overlap, but aren't one over the other.
    root, inner = RawLine(0, "( )", 65, 60, 90, 80, 14, "s"), RawLine(0, "x+1", 70, 62, 85, 74, 11, "f")
    assert drop_hidden([root, inner], [1, 2]) == [root, inner]


def test_unmapped_dots_before_a_page_number_are_a_leader() -> None:
    assert normalize_text("თვისებები\x08\ufffd\ufffd\ufffd\ufffd\ufffd14") == "თვისებები ... 14"
