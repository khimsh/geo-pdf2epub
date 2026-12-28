"""A dictionary's words: bold, one entry to a paragraph, laid out as entries."""

from __future__ import annotations

from geo_pdf2epub import epub, extract, typography
from geo_pdf2epub.models import BOLD_OFF, BOLD_ON, Chapter, Paragraph, ParagraphKind, RawLine
from geo_pdf2epub.paragraphs import build_paragraphs

ENTRY = f"{BOLD_ON}აგენტ-ი{BOLD_OFF} (აგენტისა) – რწმუნებული."


def text(t: str, kind: ParagraphKind = ParagraphKind.TEXT) -> Paragraph:
    return Paragraph(t, 0, kind)


def test_the_old_capitals_are_bold() -> None:
    assert extract.span_style({"font": "ABCDEF+AcadMtavr", "flags": 4}) == (True, False)
    assert extract.span_style({"font": "AcadNusx", "flags": 4}) == (False, False)


def test_bold_covers_the_word_and_not_the_bracket() -> None:
    def fixed(t: str) -> str:
        return typography.fix([text(t)], [])[0][0].text

    on, off = BOLD_ON, BOLD_OFF
    assert fixed(f"{on}ყანდ{off}-{on}ი{off} (ყანდისა)") == f"{on}ყანდ-ი{off} (ყანდისა)"
    assert fixed(f"{on}რეჟიმ-{off}ი (რეჟიმისა)") == f"{on}რეჟიმ-ი{off} (რეჟიმისა)"
    assert fixed(f"{on}რეჟიმ-ი ({off}რეჟიმისა)") == f"{on}რეჟიმ-ი{off} (რეჟიმისა)"


def test_entries_are_laid_out_as_entries_in_a_dictionary_only() -> None:
    chapter = Chapter("ა", [text(ENTRY)] * 3)
    assert epub._entries(chapter) == 3
    assert '<p class="entry"><b>აგენტ-ი</b>' in epub._chapter_html(chapter, "", {}, entries=True)
    assert "entry" not in epub._chapter_html(chapter, "", {})
    assert epub._entries(Chapter("t", [text(ENTRY), *[text("ჩვეულებრივი აბზაცი.")] * 3])) == 0


def test_words_on_their_own_line_stand_over_their_meaning() -> None:
    term = [text(f"{BOLD_ON}ავგიას თავლა{BOLD_OFF}"), text("უსუფთაობის სინონიმია.")]
    pause = text("", ParagraphKind.SCENE_BREAK)
    html = epub._chapter_html(Chapter("t", [*term * 4, pause, *term, pause, text("ბოლო.")]), "", {})
    assert html.count('<p class="term">') == 5
    assert html.count("<hr/>") == 1  # the space before a word is no scene break


def test_a_dash_on_an_entrys_deeper_line_goes_on_with_it() -> None:
    def line(y: float, t: str, x0: float) -> RawLine:
        return RawLine(page=0, text=t, x0=x0, y0=y, x1=456, y1=y + 11, font_size=11, font="f")

    rows: list[RawLine] = []
    for k, letter in enumerate("აბგდევზთიკლმ"):
        y = 60 + 65 * k
        rows += [line(y, f"{letter}გენტი ({letter}გენტისა) [ლათ. verbum ძველი]", 144), line(y + 13, "– მისი მნიშვნელობა და", 171)]
        rows += [line(y + 26, "გამოყენება სხვადასხვა დროს და", 171), line(y + 39, "სხვადასხვა ადგილას.", 171)]
    paras, _ = build_paragraphs(rows)
    assert len(paras) == 12 and all("] – მისი" in p.text for p in paras)


def test_a_bold_word_after_a_finished_entry_starts_the_next() -> None:
    def line(y: float, t: str) -> RawLine:
        return RawLine(page=0, text=t, x0=144, y0=y, x1=456, y1=y + 11, font_size=11, font="f")

    words = "აბგდევზთიკლმ"
    paras, _ = build_paragraphs(
        [line(60 + 13 * k, f"{BOLD_ON}{c}გენტი{BOLD_OFF} – მისი მნიშვნელობა.") for k, c in enumerate(words)]
    )
    assert len(paras) == len(words)
