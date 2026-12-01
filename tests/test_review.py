from __future__ import annotations

import re
from pathlib import Path

from typer.testing import CliRunner

from geo_pdf2epub.cli import app
from geo_pdf2epub.messages import note
from geo_pdf2epub.metadata import Metadata
from geo_pdf2epub.models import Chapter, Crop, Look, NoteKind, Paragraph
from geo_pdf2epub.pipeline import convert, review
from geo_pdf2epub.review import looks, ordered, render


def cards(html: str) -> dict[str, str]:
    """Each card's HTML by its note key."""
    return {
        re.search(r'data-id="[^|]*\|([^|]*)\|', a).group(1): a  # type: ignore[union-attr]
        for a in re.findall(r"<article.*?</article>", html, re.S)
    }


def test_review_shows_the_pdf_spot_and_the_epub_text(sample_pdf: bytes) -> None:
    result = convert(sample_pdf, title="t")
    by_key = cards(review(result, sample_pdf, "en"))
    kept = by_key["hyphen.kept_counts"]
    # "ნელ-" at the line end and "ნელა" below it, both highlighted: not
    # the "ნელ-ნელა" on one line further up the page.
    boxes = [
        tuple(float(v) for v in m)
        for m in re.findall(r'class="hl" style="left:([\d.]+)%;top:([\d.]+)%', kept)
    ]
    assert len(boxes) == 2
    (x1, y1), (x2, y2) = boxes
    assert y2 > y1 and x2 < x1  # the second part starts the next line
    assert "data:image/jpeg;base64," in kept
    assert "<mark>ნელ-ნელა</mark>" in kept
    assert "not found" not in kept
    assert "<mark>ფანჯრასთან</mark>" in by_key["hyphen.unseen"]
    # A note about the whole book has no picture: the decision says it all.
    assert "<img" not in by_key["para.ragged"]


def test_review_without_a_pdf_says_so(sample_pdf: bytes) -> None:
    result = convert(sample_pdf, title="t")
    html = review(result, None, "en")
    assert "<img" not in html
    assert "no PDF (converted from JSON)" in cards(html)["hyphen.kept_counts"]


def test_where_to_look_for_each_kind_of_note() -> None:
    notes = [
        note(4, NoteKind.HYPHEN, "hyphen.kept_redup", "ცალ-|ცალკე"),
        note(5, NoteKind.TYPOGRAPHY, "typo.underscore_dash", "ა _ ბ → ა – ბ; გ _ დ → გ – დ", n=2),
        note(6, NoteKind.FOOTNOTE, "footnote.linked", "1, 2", n=2),
        note(7, NoteKind.IMAGE, "image.repeated", "images/image_0001.jpg 50×50pt", n=4),
    ]
    assert looks(notes) == [
        Look(4, "ცალ-", near="ცალკე", below=True),
        Look(5, "ა _ ბ"),
        None,  # the whole book
        Look(7, ""),  # the whole page shows the picture
    ]


def test_cards_say_what_was_left_out_and_what_was_not_found() -> None:
    notes = [
        note(0, NoteKind.HEADER_FOOTER, "clean.edge", "სიყვარული", side="top", n=9, y=20.0),
        note(0, NoteKind.HEADING, "heading.in_chapter", "სათაური აქ"),
    ]
    crops: list[Crop | None] = [Crop(b"jpg"), Crop(b"jpg", missed=True)]
    chapters = [Chapter(title="t", paragraphs=[Paragraph("სხვა ტექსტი", 0)])]
    by_key = cards(render(ordered(notes), crops, chapters, Metadata(title="t"), "en"))
    assert "left out of the EPUB" in by_key["clean.edge"]
    assert "not found on the page: the whole page is shown" in by_key["heading.in_chapter"]
    assert "not found in the EPUB text" in by_key["heading.in_chapter"]


def test_page_lists_book_details_and_is_georgian_by_default() -> None:
    meta = Metadata(title="სალომე", author="ოსკარ უაილდი", translator="X")
    html = render([], [], [], meta)
    assert '<html lang="ka">' in html
    assert "<dt>მთარგმნელი</dt><dd>X</dd>" in html
    assert "გადასამოწმებელი გადაწყვეტილებები არ არის." in html


def test_card_ids_are_stable_and_escaped() -> None:
    n = note(2, NoteKind.OTHER, "para.unindented_top", 'ის თქვა: "კი"')
    html = render([n], [None], [], Metadata(title="t"), "en")
    assert 'data-id="2|para.unindented_top|ის თქვა: &quot;კი&quot;"' in html


def test_page_loads_nothing_and_book_text_cannot_run_code() -> None:
    """Book text comes from an untrusted PDF and the page opens in a browser."""
    evil = '</script><script>alert(1)</script><img src="https://x.test/a">'
    meta = Metadata(title=evil, author=evil, isbn=None)
    html = render([note(1, NoteKind.OTHER, "para.unindented_top", evil)], [None], [], meta)
    # Only the page's own inline style and script, and data: pictures, run.
    assert "default-src 'none'; img-src data:;" in html
    assert html.count("<script>") == 1 and "alert(1)</script>" not in html
    assert 'src="https://' not in html


def test_cli_writes_the_review_page(sample_pdf: bytes, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(sample_pdf)
    result = CliRunner().invoke(app, ["convert", str(pdf), "--review", "--report-lang", "en"])
    assert result.exit_code == 0, result.output
    page = tmp_path / "book.review.html"
    assert page.exists()
    assert "book.review.html" in result.output
    assert "Decisions to check" in page.read_text(encoding="utf-8")
