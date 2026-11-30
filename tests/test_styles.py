"""Bold and italic from the PDF, carried as markers and rendered as <b>/<i>."""

from __future__ import annotations

import io
import zipfile
from html import escape
from typing import Any

from geo_pdf2epub.chapters import split_chapters
from geo_pdf2epub.clean import remove_page_furniture
from geo_pdf2epub.epub import _styled, build_epub
from geo_pdf2epub.extract import char_slant, span_style, split_slanted, styled_text
from geo_pdf2epub.footnotes import extract_footnotes
from geo_pdf2epub.hyphens import Dehyphenator
from geo_pdf2epub.models import (
    BOLD_OFF as B1,
    BOLD_ON as B0,
    ITALIC_OFF as I1,
    ITALIC_ON as I0,
    Chapter,
    Paragraph,
    ParagraphKind,
    RawLine,
    plain,
)


def span(text: str, font: str = "BPGSans", flags: int = 0) -> dict[str, Any]:
    return {"text": text, "font": font, "flags": flags}


def html(text: str) -> str:
    return _styled(text, escape)


# --- extraction -------------------------------------------------------------


def test_style_from_flags_or_font_name() -> None:
    assert span_style(span("a", flags=16)) == (True, False)
    assert span_style(span("a", flags=2)) == (False, True)
    assert span_style(span("a", font="BookAntiqua-Bold")) == (True, False)
    assert span_style(span("a", font="Arial-BoldItalicMT")) == (True, True)
    assert span_style(span("a", font="Sylfaen-Oblique")) == (False, True)
    assert span_style(span("a", font="BPGSansRegularGPL&GNU")) == (False, False)


def test_styled_text_keeps_spaces_outside_runs() -> None:
    spans = [
        span("იუნს მატარებელი უნდა. "),
        span("Märklin", "BookAntiqua-Bold", 20),
        span("-ის მატარებელი."),
    ]
    assert styled_text(spans) == f"იუნს მატარებელი უნდა. {B0}Märklin{B1}-ის მატარებელი."


def test_styled_text_closes_runs_at_line_end() -> None:
    spans = [span("ჩვეულებრივი "), span("დახრილი ", flags=2), span("და მსხვილი", flags=18)]
    assert styled_text(spans) == f"ჩვეულებრივი {I0}დახრილი {B0}და მსხვილი{I1}{B1}"


# --- rendering --------------------------------------------------------------


def test_render_bold_word() -> None:
    assert html(f"უნდა. {B0}Märklin{B1}-ის") == "უნდა. <b>Märklin</b>-ის"


def test_render_overlapping_styles_as_valid_nesting() -> None:
    # b on, i on, b off, i off: tags must not overlap.
    assert html(f"{B0}ა{I0}ბ{B1}გ{I1}დ") == "<b>ა</b><b><i>ბ</i></b><i>გ</i>დ"


def test_render_merges_runs_split_by_space_and_skips_empty_runs() -> None:
    assert html(f"{B0}ერთი{B1} {B0}ორი{B1}") == "<b>ერთი ორი</b>"
    assert html(f"ა{B0}{B1}ბ") == "აბ"


def test_render_escapes_text() -> None:
    assert html(f"{I0}a < b{I1}") == "<i>a &lt; b</i>"


def test_epub_paragraph_with_italics_and_plain_heading() -> None:
    chapter = Chapter(
        title="თავი I",
        paragraphs=[
            Paragraph(f"{B0}ქვესათაური{B1}", 0, ParagraphKind.HEADING),
            Paragraph(f"წაიკითხა {I0}„ვეფხისტყაოსანი“{I1}.", 0),
        ],
    )
    with zipfile.ZipFile(io.BytesIO(build_epub([chapter], title="t"))) as z:
        page = z.read("EPUB/chapter_001.xhtml").decode()
    assert "<h2>ქვესათაური</h2>" in page
    assert "<p>წაიკითხა <i>„ვეფხისტყაოსანი“</i>.</p>" in page


# --- other stages see through the markers -----------------------------------


def test_bold_word_split_across_lines_is_joined() -> None:
    d = Dehyphenator.from_lines(["არასოდეს არ"])
    text, _ = d.join(f"და {B0}არასო-{B1}", f"{B0}დეს{B1} მივალთ.", page=0)
    assert plain(text) == "და არასოდეს მივალთ."
    assert html(text) == "და <b>არასოდეს</b> მივალთ."


def line(page: int, y: float, text: str, size: float = 12.0) -> RawLine:
    return RawLine(page=page, text=text, x0=36, y0=y, x1=380, y1=y + size, font_size=size, font="f")


def test_bold_page_number_and_header_are_removed() -> None:
    words = "ზღვა ქარი ღამე მთა".split()
    lines = [
        ln
        for p in range(4)
        for ln in [
            line(p, 20, f"{B0}სიყვარული{B1}", 9),
            *(line(p, 40 + 18 * k, f"{words[p]} {words[k]} და სხვა") for k in range(4)),
            line(p, 560, f"{B0}{p + 7}{B1}", 9),
        ]
    ]
    kept, notes = remove_page_furniture(lines)
    assert len(kept) == 16
    assert {n.context for n in notes} == {"სიყვარული", "7, 8, 9, 10"}


def test_bold_chapter_heading_is_detected_with_plain_title() -> None:
    paras = [
        Paragraph(f"{B0}თავი I{B1}", 0, ParagraphKind.HEADING, font_size=22),
        Paragraph("ტექსტი.", 0),
    ]
    chapters, _ = split_chapters(paras, default_title="წიგნი")
    assert [c.title for c in chapters] == ["თავი I"]


def test_footnote_with_italic_text_keeps_style() -> None:
    lines = [
        *(line(0, 30 + 18 * k, f"ტექსტი {w} იყო") for k, w in enumerate("აბგდევ")),
        line(0, 140, "სიტყვა9 აქ."),
        line(0, 520, f"9 {I0}რიგ ვედა{I1}, წიგნი X.", 10.2),
    ]
    _, fns, _ = extract_footnotes(lines)
    assert [(f.label, f.text) for f in fns] == [("9", f"{I0}რიგ ვედა{I1}, წიგნი X.")]


# --- synthetic (slanted) italic ---------------------------------------------


def raw_span(chars: list[tuple[str, float]], font: str = "BPGSans") -> dict[str, Any]:
    """A rawdict-style span; each char is (text, slant), 12pt, descender -0.292."""
    out, x = [], 50.0
    for c, slant in chars:
        lean = slant * 0.292 * 12  # how far the glyph box leans left
        out.append({"c": c, "origin": (x, 455.0), "bbox": (x - lean, 445.0, x + 6, 458.0)})
        x += 6
    return {"font": font, "flags": 0, "size": 12.0, "descender": -0.292, "chars": out}


def test_char_slant_measures_lean() -> None:
    span = raw_span([("ა", 0.0), ("ბ", 0.3333)])
    assert char_slant(span["chars"][0], span) == 0.0
    assert abs(char_slant(span["chars"][1], span) - 0.3333) < 1e-6


def test_split_slanted_marks_fake_italic_runs() -> None:
    # "ის თქვა: თმაზე მომეფერე." with the quote slanted (Word's fake italic).
    chars = [(c, 0.0) for c in "ის თქვა: "] + [(c, 0.3333) for c in "თმაზე მომეფერე."]
    parts = split_slanted(raw_span(chars))
    assert [(p["text"], p["slanted"]) for p in parts] == [
        ("ის თქვა: ", False),
        ("თმაზე მომეფერე.", True),
    ]
    assert styled_text(parts) == f"ის თქვა: {I0}თმაზე მომეფერე.{I1}"


def test_rotated_text_is_never_slanted() -> None:
    parts = split_slanted(raw_span([("ა", 0.3333)]), upright=False)
    assert [p["slanted"] for p in parts] == [False]


def test_headings_keep_italics_but_not_bold() -> None:
    paras = [
        Paragraph(f"{B0}თავი I. {I0}ოდისეა{I1}{B1}", 0, ParagraphKind.HEADING, font_size=22),
        Paragraph(f"{B0}ქვესათაური {I0}ლათინურად{I1}{B1}", 0, ParagraphKind.HEADING),
        Paragraph("ტექსტი.", 0),
    ]
    chapters, _ = split_chapters(paras, default_title="წიგნი")
    chapters[0].paragraphs.append(
        Paragraph(f"{B0}შუალედი {I0}ბერძნულად{I1}{B1}", 0, ParagraphKind.HEADING)
    )
    # The plain title is for the table of contents; a subtitle joins it.
    assert [c.title for c in chapters] == ["თავი I. ოდისეა. ქვესათაური ლათინურად"]
    with zipfile.ZipFile(io.BytesIO(build_epub(chapters, title="t"))) as z:
        page = z.read("EPUB/chapter_001.xhtml").decode()
        nav = z.read("EPUB/nav.xhtml").decode()
    assert "<h1>თავი I. <i>ოდისეა</i>. ქვესათაური <i>ლათინურად</i></h1>" in page
    assert "<h2>შუალედი <i>ბერძნულად</i></h2>" in page
    assert "<b>" not in page
    assert ">თავი I. ოდისეა. ქვესათაური ლათინურად<" in nav
