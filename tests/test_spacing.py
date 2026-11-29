"""Letter-spaced words rejoined: "პ ი რ ვ ე ლ ი" -> "პირველი"."""

from __future__ import annotations

import io
import zipfile

from geo_pdf2epub.epub import build_epub
from geo_pdf2epub.models import (
    BOLD_OFF,
    BOLD_ON,
    ITALIC_ON,
    SPACED_OFF,
    SPACED_ON,
    Chapter,
    Paragraph,
    RawLine,
    plain,
)
from geo_pdf2epub.spacing import join_spaced, join_spaced_lines


def test_double_spaces_separate_words() -> None:
    text, words = join_spaced("პ ი რ ვ ე ლ ი  ნ ა წ ი ლ ი ს  დ ა ს ა ს რ უ ლ ი")
    assert text == f"{SPACED_ON}პირველი ნაწილის დასასრული{SPACED_OFF}"
    assert words == ["პირველი ნაწილის დასასრული"]


def test_run_stops_before_a_normal_word() -> None:
    # Céline: only "უფრო" is spaced out.
    text, _ = join_spaced("თვალის დევნება უ ფ რ ო რთული აღმოჩნდა")
    assert plain(text) == "თვალის დევნება უფრო რთული აღმოჩნდა"
    assert f"{SPACED_ON}უფრო{SPACED_OFF} რთული" in text


def test_style_markers_inside_the_run_are_kept() -> None:
    # Alice, footnote 1: bold ends right after the spaced word.
    text, _ = join_spaced(f"{BOLD_ON}{ITALIC_ON}მ ი ლ ი{BOLD_OFF} - სიგრძის საზომი")
    assert text == f"{BOLD_ON}{ITALIC_ON}{SPACED_ON}მილი{SPACED_OFF}{BOLD_OFF} - სიგრძის საზომი"


def test_ordinary_text_is_left_alone() -> None:
    for text in (
        "ა. ბ. გ. ხარაიშვილი",  # initials
        "ა, ბ, გ პუნქტები",  # list letters
        "ო ღმერთო, ა ეს არის",  # single-letter words, but not three in a row
        "ნელ-ნელა კი",
    ):
        assert join_spaced(text) == (text, [])


def test_lines_get_a_note_per_joined_word() -> None:
    line = RawLine(page=4, text="ს ა მ ი", x0=0, y0=0, x1=50, y1=12, font_size=12, font="f")
    out, notes = join_spaced_lines([line])
    assert plain(out[0].text) == "სამი"
    assert [(n.page, n.context) for n in notes] == [(4, "სამი")]


def test_epub_shows_spaced_emphasis() -> None:
    para = Paragraph(f"დევნება {SPACED_ON}უფრო{SPACED_OFF} რთული", 0)
    with zipfile.ZipFile(io.BytesIO(build_epub([Chapter("t", [para])], title="t"))) as z:
        html = z.read("EPUB/chapter_001.xhtml").decode()
        css = z.read("EPUB/style.css").decode()
    assert '<p>დევნება <span class="spaced">უფრო</span> რთული</p>' in html
    assert "span.spaced { letter-spacing" in css
