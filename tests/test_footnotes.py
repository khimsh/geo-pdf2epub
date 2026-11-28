from __future__ import annotations

import io
import zipfile

from geo_pdf2epub.footnotes import extract_footnotes
from geo_pdf2epub.models import FOOTNOTE_REF, NoteKind, RawLine, footnote_ref
from geo_pdf2epub.pipeline import convert_lines

BODY_WORDS = "ზღვა ქარი ღამე მთა ტყე ქალაქი ქუჩა სახლი ფანჯარა კარი".split()


def line(page: int, y: float, text: str, size: float = 12.0) -> RawLine:
    return RawLine(
        page=page, text=text, x0=28, y0=y, x1=390, y1=y + size, font_size=size, font="f"
    )


def body(page: int, *extra: str) -> list[RawLine]:
    texts = [f"{w} და {BODY_WORDS[page]} იყო" for w in BODY_WORDS[:6]] + list(extra)
    return [line(page, 30 + 18 * k, t) for k, t in enumerate(texts)]


def texts(lines: list[RawLine]) -> list[str]:
    return [ln.text for ln in lines]


def test_moves_footnote_and_links_marker() -> None:
    lines = [
        *body(0, "შებმული სიმიტარი9 და სიმდიდრე."),
        line(0, 520, "9 სიმიტარი – მოხრილი ხმალი.", 10.2),
    ]
    kept, fns, notes = extract_footnotes(lines)
    assert [(f.id, f.label, f.text) for f in fns] == [(1, "9", "სიმიტარი – მოხრილი ხმალი.")]
    assert kept[-1].text == f"შებმული სიმიტარი{footnote_ref(1)} და სიმდიდრე."
    assert len(kept) == 7
    assert notes[0].kind == NoteKind.FOOTNOTE


def test_two_footnotes_and_continuation_lines() -> None:
    lines = [
        *body(0, "„ქადაგება მთაზე“5 წაუკითხე. ვუჰიდან6, ან"),
        line(0, 490, "5 მათეს სახარება 5, 6, 7.", 10.2),
        line(0, 505, "6 ჩვ.წ. XVI საუკუნის კრებული, დღევან-", 10.2),
        line(0, 520, "დელი გვატემალადან.", 10.2),
    ]
    kept, fns, _ = extract_footnotes(lines)
    assert [(f.label, f.text) for f in fns] == [
        ("5", "მათეს სახარება 5, 6, 7."),
        ("6", "ჩვ.წ. XVI საუკუნის კრებული, დღევანდელი გვატემალადან."),
    ]
    assert kept[-1].text == (
        f"„ქადაგება მთაზე“{footnote_ref(1)} წაუკითხე. ვუჰიდან{footnote_ref(2)}, ან"
    )


def test_small_text_without_marker_is_not_a_footnote() -> None:
    # A poem or epigraph in small type at the page bottom stays in the text.
    lines = [*body(0), line(0, 520, "1 ერთი ლექსის სტრიქონი", 10.2)]
    kept, fns, notes = extract_footnotes(lines)
    assert fns == [] and notes == []
    assert texts(kept) == texts(lines)


def test_small_text_at_top_is_ignored() -> None:
    lines = [line(0, 10, "2 ეპიგრაფი", 10.2), *body(0, "სიტყვა2 აქ.")]
    kept, fns, _ = extract_footnotes(lines)
    assert fns == []
    assert texts(kept) == texts(lines)


def test_footnote_ids_are_unique_when_labels_restart() -> None:
    lines = [
        *body(0, "პირველი1 აქ."),
        line(0, 520, "1 პირველი შენიშვნა.", 10.2),
        *body(1, "მეორე1 აქ."),
        line(1, 520, "1 მეორე შენიშვნა.", 10.2),
    ]
    kept, fns, _ = extract_footnotes(lines)
    assert [(f.id, f.label) for f in fns] == [(1, "1"), (2, "1")]
    refs = [m.group(1) for ln in kept for m in FOOTNOTE_REF.finditer(ln.text)]
    assert refs == ["1", "2"]


def test_epub_renders_noteref_and_footnote() -> None:
    lines = [
        *body(0, "შებმული სიმიტარი9 და სიმდიდრე."),
        line(0, 520, "9 სიმიტარი – მოხრილი ხმალი.", 10.2),
    ]
    result = convert_lines(lines, title="t")
    with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
        html = z.read("EPUB/chapter_001.xhtml").decode()
    assert (
        'სიმიტარი<a class="noteref" epub:type="noteref" id="fnref1" href="#fn1">'
        "<sup>9</sup></a> და" in html
    )
    assert '<aside epub:type="footnote" id="fn1">' in html
    assert "სიმიტარი – მოხრილი ხმალი." in html
    assert "" not in html


def test_marker_at_end_of_italic_line() -> None:
    # "ფეხსაცმელი.1" closes an italic (slanted) line: a style marker follows.
    lines = [
        *body(0, "მძიმე ბერეტი და ფეხსაცმელი.1"),
        line(0, 520, "1 ლექსები თარგმნა ბაჩანა ჩაბრაძემ.", 10.0),
    ]
    kept, fns, _ = extract_footnotes(lines)
    assert [f.label for f in fns] == ["1"]
    assert kept[-1].text == f"მძიმე ბერეტი და ფეხსაცმელი.{footnote_ref(1)}"
