from __future__ import annotations

import io
import zipfile
from dataclasses import replace

from geo_pdf2epub.footnotes import extract_footnotes
from geo_pdf2epub.models import BOLD_OFF, BOLD_ON, FOOTNOTE_REF, NoteKind, RawLine, footnote_ref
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


def test_epub_renders_noteref_and_endnote() -> None:
    lines = [
        *body(0, "შებმული სიმიტარი9 და სიმდიდრე."),
        line(0, 520, "9 სიმიტარი – მოხრილი ხმალი.", 10.2),
    ]
    result = convert_lines(lines, title="t")
    with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
        html = z.read("EPUB/chapter_001.xhtml").decode()
        notes = z.read("EPUB/notes.xhtml").decode()
        nav = z.read("EPUB/nav.xhtml").decode()
    # The PDF's label (9) is replaced by the note's number in the book.
    assert (
        'სიმიტარი<a class="noteref" epub:type="noteref" role="doc-noteref" id="noteref1" '
        'href="notes.xhtml#note1"><sup>1</sup></a> და' in html
    )
    assert "სიმიტარი – მოხრილი ხმალი." not in html
    assert '<li id="note1" epub:type="endnote">' in notes
    assert 'href="chapter_001.xhtml#noteref1" role="doc-backlink">1.</a> სიმიტარი – მოხრილი ხმალი.' in notes
    assert 'href="notes.xhtml"' in nav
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


# --- footnotes continued on the next page -----------------------------------


def small(page: int, y: float, text: str, x0: float = 28) -> RawLine:
    return RawLine(page=page, text=text, x0=x0, y0=y, x1=390, y1=y + 10.2,
                   font_size=10.2, font="f")


def test_footnote_continued_on_the_next_page_is_joined() -> None:
    lines = [
        *body(0, "ნორმანები11 მოვიდნენ."),
        small(0, 505, "11 სკანდინავიური მოდგმის ტომი, X საუკუნეში დასახ-"),
        small(0, 520, "ლდნენ საფრანგეთის ჩრდილოეთში და"),
        *body(1, "ედუინი12 და მორკარი."),
        small(1, 490, "ნორმანდიის სამთავრო შექმნეს."),  # rest of 11
        small(1, 505, "12 ნორმანთა დროინდელი ისტორიული პირი."),
    ]
    kept, fns, notes = extract_footnotes(lines)
    assert [(f.label, f.text) for f in fns] == [
        ("11", "სკანდინავიური მოდგმის ტომი, X საუკუნეში დასახლდნენ საფრანგეთის "
               "ჩრდილოეთში და ნორმანდიის სამთავრო შექმნეს."),
        ("12", "ნორმანთა დროინდელი ისტორიული პირი."),
    ]
    assert all(ln.font_size == 12.0 for ln in kept)  # nothing small left in the text
    assert "footnote 11 continues from the previous page" in notes[0].decision


def test_continuation_on_a_page_without_own_footnotes() -> None:
    lines = [
        *body(0, "სიმიტარი9 ეკიდა."),
        small(0, 520, "9 სიმიტარი – მოხრილი"),
        *body(1),
        small(1, 520, "ხმალი."),
    ]
    kept, fns, _ = extract_footnotes(lines)
    assert [f.text for f in fns] == ["სიმიტარი – მოხრილი ხმალი."]
    assert len(kept) == 13


def test_small_text_after_a_footnote_page_needs_the_same_margin() -> None:
    # A centered epigraph at the bottom of the next page isn't a continuation.
    lines = [
        *body(0, "სიმიტარი9 ეკიდა."),
        small(0, 520, "9 სიმიტარი – მოხრილი ხმალი."),
        *body(1),
        small(1, 520, "„ვინც დათრგუნა თავისი სურვილები“", x0=120),
    ]
    kept, fns, _ = extract_footnotes(lines)
    assert [f.text for f in fns] == ["სიმიტარი – მოხრილი ხმალი."]
    assert kept[-1].text == "„ვინც დათრგუნა თავისი სურვილები“"


def test_small_text_two_pages_later_is_not_a_continuation() -> None:
    lines = [
        *body(0, "სიმიტარი9 ეკიდა."),
        small(0, 520, "9 სიმიტარი – მოხრილი"),
        *body(1),
        *body(2),
        small(2, 520, "ხმალი."),
    ]
    kept, fns, _ = extract_footnotes(lines)
    assert [f.text for f in fns] == ["სიმიტარი – მოხრილი"]
    assert kept[-1].text == "ხმალი."


def test_asterisk_footnotes() -> None:
    lines = [
        *body(0, "შებმული სიმიტარი* და ფეშტემალი**."),
        line(0, 505, "* მოხრილი ხმალი.", 10.2),
        line(0, 520, "**სარტყელი.", 10.2),
    ]
    kept, fns, _ = extract_footnotes(lines)
    assert [(f.label, f.text) for f in fns] == [("*", "მოხრილი ხმალი."), ("**", "სარტყელი.")]
    assert kept[-1].text == f"შებმული სიმიტარი{footnote_ref(1)} და ფეშტემალი{footnote_ref(2)}."


def test_scene_mark_at_page_bottom_is_not_an_asterisk_footnote() -> None:
    lines = [*body(0, "სიტყვა* აქ."), line(0, 520, "* * *", 10.2)]
    kept, fns, _ = extract_footnotes(lines)
    assert fns == [] and kept[-1].text == "* * *"


# --- numbers the PDF prints raised, with odd spacing ------------------------


def raised(page: int, text: str, *labels: str) -> list[RawLine]:
    lines = body(page, text)
    return [*lines[:-1], replace(lines[-1], raised=labels)]


def test_raised_marker_after_a_space() -> None:
    lines = [*raised(0, "შენი ბრაზის გამო 3 ", "3"), line(0, 520, "3 ლექსიდან.", 10.0)]
    kept, fns, _ = extract_footnotes(lines)
    assert [(f.label, f.text) for f in fns] == [("3", "ლექსიდან.")]
    assert kept[-1].text.strip() == f"შენი ბრაზის გამო{footnote_ref(1)}"


def test_raised_marker_after_a_space_is_not_the_last_pages_continuation() -> None:
    lines = [
        *raised(0, "დავბრუნდი2", "2"),
        small(0, 520, "2 ერთი ლექსიდან."),
        *raised(1, "ბრაზის გამო 3", "3"),
        small(1, 520, "3 მეორე ლექსიდან."),
    ]
    _, fns, _ = extract_footnotes(lines)
    assert [f.text for f in fns] == ["ერთი ლექსიდან.", "მეორე ლექსიდან."]


def test_raised_marker_between_two_words_gives_the_space_back() -> None:
    lines = [*raised(0, "მისი სულიც7მამამისს", "7"), line(0, 520, "7 ინგლისურად.", 9.0)]
    kept, fns, _ = extract_footnotes(lines)
    assert len(fns) == 1
    assert kept[-1].text == f"მისი სულიც{footnote_ref(1)} მამამისს"


def test_short_word_after_a_raised_marker_gets_its_space_back() -> None:
    for text, expected in (("ამ ოჯახს7აწვა", "ამ ოჯახს{} აწვა"), ("რომ არიან.7ის კი", "რომ არიან.{} ის კი")):
        lines = [*raised(0, text, "7"), line(0, 520, "7 იორკები.", 9.0)]
        kept, _, _ = extract_footnotes(lines)
        assert kept[-1].text == expected.format(footnote_ref(1))


def test_case_ending_after_a_raised_marker_stays_glued() -> None:
    lines = [*raised(0, "ეს Lazyboy4ის იყო", "4"), line(0, 520, "4 სავარძელი.", 9.0)]
    kept, _, _ = extract_footnotes(lines)
    assert kept[-1].text == f"ეს Lazyboy{footnote_ref(1)}ის იყო"


def test_case_ending_apart_from_its_marker_gets_a_hyphen() -> None:
    ref = footnote_ref(1)
    for text, expected in (
        (f"{BOLD_ON}schadenfreude5{BOLD_OFF} ს დოზა", f"{BOLD_ON}schadenfreude{ref}{BOLD_OFF}-ს დოზა"),
        ("სიტყვა5 ის იყო", f"სიტყვა{ref} ის იყო"),
        ("სიტყვა5 ს. ჩიტაძე", f"სიტყვა{ref} ს. ჩიტაძე"),
        ("სიტყვა.5 ს დოზა", f"სიტყვა.{ref} ს დოზა"),
    ):
        lines = [*raised(0, text, "5"), line(0, 520, "5 გერმანულად.", 9.0)]
        kept, _, _ = extract_footnotes(lines)
        assert kept[-1].text == expected


def test_footnote_number_glued_to_its_text() -> None:
    lines = [
        *raised(0, "პროექტის რაზმში6 წასულიყო.", "6"),
        line(0, 505, "6საიენტოლოგიის ცენტრი, სადაც", 10.0),
        line(0, 520, "შავ სამუშაოს ავალებენ.", 10.0),
    ]
    _, fns, _ = extract_footnotes(lines)
    assert [f.text for f in fns] == ["საიენტოლოგიის ცენტრი, სადაც შავ სამუშაოს ავალებენ."]


def test_ordinary_number_with_spaces_is_not_a_marker() -> None:
    lines = [*body(0, "დარჩა 3 დღე"), line(0, 520, "3 ეპიგრაფი.", 10.0)]
    kept, fns, _ = extract_footnotes(lines)
    assert fns == [] and kept[-1].text == "3 ეპიგრაფი."


def test_raised_marker_is_not_found_inside_an_earlier_link() -> None:
    # The first footnote's own link holds the number 1; so does the marker.
    lines = [
        *raised(0, "ერთი5 და ორი 1", "5", "1"),
        line(0, 505, "5 პირველი.", 10.0),
        line(0, 520, "1 მეორე.", 10.0),
    ]
    kept, fns, _ = extract_footnotes(lines)
    assert [f.label for f in fns] == ["5", "1"]
    assert kept[-1].text == f"ერთი{footnote_ref(1)} და ორი{footnote_ref(2)}"
