from __future__ import annotations

from dataclasses import replace

from geo_pdf2epub.models import NoteKind, Paragraph, ParagraphKind, RawLine
from geo_pdf2epub.paragraphs import build_paragraphs

LEFT, RIGHT, STEP = 36.0, 386.0, 17.7


class Page:
    """Lays out lines top to bottom like the sample book (12pt, 17.7pt spacing)."""

    def __init__(self, page: int = 0) -> None:
        self.page = page
        self.y = 37.0
        self.lines: list[RawLine] = []

    def add(
        self,
        text: str,
        *,
        indent: bool = False,
        short: bool = False,
        size: float = 12.0,
        x0: float | None = None,
        gap: float = 1.0,
    ) -> Page:
        if self.lines:
            self.y += STEP * gap
        left = x0 if x0 is not None else LEFT + (17 if indent else 0)
        self.lines.append(
            RawLine(
                page=self.page,
                text=text,
                x0=left,
                y0=self.y,
                x1=200.0 if short else RIGHT,
                y1=self.y + size,
                font_size=size,
                font="f",
            )
        )
        return self


def kinds_texts(paras: list[Paragraph]) -> list[tuple[str, str]]:
    return [(p.kind.value, p.text) for p in paras]


def test_indent_and_short_line_split_paragraphs() -> None:
    page = (
        Page()
        .add("პირველი აბზაცი იწყება", indent=True)
        .add("და აქ მთავრდება.", short=True)
        .add("მეორე აბზაცი შეწევის გარეშე")
        .add("გრძელდება", short=False)
        .add("მესამე აბზაცი.", indent=True, short=True)
    )
    paras, notes = build_paragraphs(page.lines)
    assert [p.text for p in paras] == [
        "პირველი აბზაცი იწყება და აქ მთავრდება.",
        "მეორე აბზაცი შეწევის გარეშე გრძელდება",
        "მესამე აბზაცი.",
    ]
    assert notes == []


def test_dialogue_dash_starts_paragraph_even_without_indent() -> None:
    page = Page().add("თხრობა გრძელდება").add("– რას ფიქრობ? – ჰკითხა.", short=True)
    paras, _ = build_paragraphs(page.lines)
    assert [p.text for p in paras] == ["თხრობა გრძელდება", "– რას ფიქრობ? – ჰკითხა."]


def test_hyphenated_line_break_is_resolved() -> None:
    page = (
        Page()
        .add("არასოდეს და ნელ-ნელა", indent=True)
        .add("არასო-")
        .add("დეს ნელ-")
        .add("ნელა მივალთ.", short=True)
    )
    paras, _ = build_paragraphs(page.lines)
    assert paras[0].text == "არასოდეს და ნელ-ნელა არასოდეს ნელ-ნელა მივალთ."


def test_short_line_ending_in_hyphen_continues() -> None:
    page = Page().add("გრძელი ხაზი", indent=True).add("და ნელ-", short=True).add(
        "ნელა წამოდგა.", short=True
    )
    paras, _ = build_paragraphs(page.lines)
    assert [p.text for p in paras] == ["გრძელი ხაზი და ნელ-ნელა წამოდგა."]


def test_paragraph_continues_across_pages() -> None:
    p1 = Page(0).add("გვერდის ბოლოს იწყება", indent=True)
    p2 = Page(1).add("და შემდეგ გვერდზე მთავრდება.", short=True)
    paras, _ = build_paragraphs(p1.lines + p2.lines)
    assert [p.text for p in paras] == ["გვერდის ბოლოს იწყება და შემდეგ გვერდზე მთავრდება."]
    assert paras[0].page == 0


def test_large_gap_is_scene_break() -> None:
    page = (
        Page()
        .add("ერთი სცენა", indent=True)
        .add("გრძელდება")
        .add("და მთავრდება.", short=True)
        .add("მეორე სცენა", gap=2.0)
        .add("იწყება.", short=True)
    )
    paras, _ = build_paragraphs(page.lines)
    assert kinds_texts(paras) == [
        ("text", "ერთი სცენა გრძელდება და მთავრდება."),
        ("scene_break", ""),
        ("text", "მეორე სცენა იწყება."),
    ]


def test_star_line_is_scene_break() -> None:
    page = (
        Page()
        .add("ერთი.", indent=True, short=True)
        .add("* * *", x0=190, short=True)
        .add("ორი.", short=True)
    )
    paras, _ = build_paragraphs(page.lines)
    assert [p.kind for p in paras] == [
        ParagraphKind.TEXT,
        ParagraphKind.SCENE_BREAK,
        ParagraphKind.TEXT,
    ]


def test_large_font_is_heading() -> None:
    page = (
        Page()
        .add("თავი პირველი", size=18, x0=140, short=True)
        .add("ტექსტი იწყება", indent=True)
        .add("და მთავრდება.", short=True)
    )
    paras, _ = build_paragraphs(page.lines)
    assert kinds_texts(paras) == [
        ("heading", "თავი პირველი"),
        ("text", "ტექსტი იწყება და მთავრდება."),
    ]


def test_unindented_paragraph_at_page_top_gets_note() -> None:
    # In a book that indents paragraphs, an unindented start right after a
    # page break is probably a scene break we can't see.
    p1 = Page(0)
    for _ in range(5):
        p1.add("აბზაცი", indent=True).add("მთავრდება.", short=True)
    p2 = Page(1).add("ახალი სცენა").add("იწყება?", short=True)
    paras, notes = build_paragraphs(p1.lines + p2.lines)
    assert paras[-1].text == "ახალი სცენა იწყება?"
    assert [n.kind for n in notes] == [NoteKind.OTHER]
    assert notes[0].page == 1


def test_unindented_dash_continues_paragraph_in_indented_book() -> None:
    # "– ამბობს ვიბეკე." is the rest of the quote, not new dialogue.
    page = (
        Page()
        .add("– კარგია, – ამბობს კაცი,", indent=True)
        .add("სველ თმას უკან იწევს. ცხოვრება")
        .add("ასეთი ბინარია, როგორიც გვგონია,")
        .add("– ამბობს ვიბეკე.", short=True)
        .add("– შენ?", indent=True, short=True)
    )
    paras, _ = build_paragraphs(page.lines)
    assert [p.text for p in paras] == [
        "– კარგია, – ამბობს კაცი, სველ თმას უკან იწევს. ცხოვრება"
        " ასეთი ბინარია, როგორიც გვგონია, – ამბობს ვიბეკე.",
        "– შენ?",
    ]


def test_wrapped_heading_stays_one_heading() -> None:
    page = (
        Page()
        .add("თავი", size=18, x0=170, short=True)
        .add("პირველი", size=18, x0=160, short=True)
        .add("ტექსტი იწყება", indent=True)
        .add("და გრძელდება", short=False)
        .add("და მთავრდება.", short=True)
    )
    paras, _ = build_paragraphs(page.lines)
    assert kinds_texts(paras)[0] == ("heading", "თავი პირველი")
    assert paras[0].font_size == 18


# --- indents typed as spaces, and gaps that aren't scene breaks -------------


def test_indent_typed_as_spaces_starts_a_paragraph() -> None:
    # Cortázar: every line's box starts at the margin; the indent is spaces.
    page = (
        Page()
        .add("    როცა ალანა და ოსირისი მიმზერენ, მათ თვალებში")
        .add("სიცრუეს ვერ ვამჩნევ და ეს მუდმივი")
        .add("ურთიერთკავშირია.", short=True)
        .add("    უცნაურია: დიდი ხანია ხელი ავიღე სურვილზე,")
        .add("მაგრამ ვერ ვგრძნობ.", short=True)
    )
    assert [t for _, t in kinds_texts(build_paragraphs(page.lines)[0])] == [
        "როცა ალანა და ოსირისი მიმზერენ, მათ თვალებში სიცრუეს ვერ ვამჩნევ და ეს მუდმივი ურთიერთკავშირია.",
        "უცნაურია: დიდი ხანია ხელი ავიღე სურვილზე, მაგრამ ვერ ვგრძნობ.",
    ]


def test_wide_gap_in_mid_sentence_is_ignored() -> None:
    page = (
        Page()
        .add("ერთი სცენა", indent=True)
        .add("იქ სხვა სამეფოა, იქ სხვა ალანა")
        .add("სუნთქავს.", gap=1.7, short=True)
    )
    assert kinds_texts(build_paragraphs(page.lines)[0]) == [
        ("text", "ერთი სცენა იქ სხვა სამეფოა, იქ სხვა ალანა სუნთქავს."),
    ]


def test_wide_gap_after_a_colon_starts_a_paragraph_not_a_scene() -> None:
    page = (
        Page()
        .add("ტყუილმა კუმ ამოიოხრა და", indent=True)
        .add("სიმღერა დაიწყო:", short=True)
        .add("აი, მსუყე, მწვანე, მშვენიერი წვენი.", gap=2.0, short=True)
    )
    assert kinds_texts(build_paragraphs(page.lines)[0]) == [
        ("text", "ტყუილმა კუმ ამოიოხრა და სიმღერა დაიწყო:"),
        ("text", "აი, მსუყე, მწვანე, მშვენიერი წვენი."),
    ]


def test_lines_shifted_right_in_mid_sentence_stay_in_the_paragraph() -> None:
    # Akutagawa: full lines shifted a little right, at an indent no
    # paragraph uses, look indented; the sentence runs on through them.
    page = Page()
    for n in range(5):
        page.add(f"აბზაცი {n} იწყება", indent=True).add("გრძელდება").add("და მთავრდება.", short=True)
    page.add("– ოთხი დღის უკან მოხდა ეს შემთხვევა. ფარიკაობის სკოლაში", indent=True)
    page.add("ასპარეზობა იყო გამართული, თქვენი ბრწყინვალების", x0=LEFT + 26)
    page.add("ხოლმე. კაძუმასც მე დამევალა.", x0=LEFT + 26, short=True)
    texts = [p.text for p in build_paragraphs(page.lines)[0]]
    assert texts[-1] == (
        "– ოთხი დღის უკან მოხდა ეს შემთხვევა. ფარიკაობის სკოლაში"
        " ასპარეზობა იყო გამართული, თქვენი ბრწყინვალების ხოლმე. კაძუმასც მე დამევალა."
    )


def test_full_line_without_full_stop_before_a_usual_indent_ends_its_paragraph() -> None:
    # A subtitle or a draft broken off: the next line has the usual indent.
    page = Page()
    for n in range(5):
        page.add(f"აბზაცი {n} იწყება", indent=True).add("გრძელდება").add("და მთავრდება.", short=True)
    page.add("ეძღვნება მისტერ კრომლსს და მის გამოსვლას ამ სცენაზე", indent=True)
    page.add("ათასნაირი ფიქრით აფორიაქებული ნიკოლასი წავიდა.", indent=True, short=True)
    texts = [p.text for p in build_paragraphs(page.lines)[0]]
    assert texts[-2:] == [
        "ეძღვნება მისტერ კრომლსს და მის გამოსვლას ამ სცენაზე",
        "ათასნაირი ფიქრით აფორიაქებული ნიკოლასი წავიდა.",
    ]


def _typed_with_breaks(count: int) -> Page:
    """Paragraphs whose sentence breaks off on a short line, as in Shantaram."""
    page = Page()
    for n in range(count):
        page.add(f"აეროპორტის შენობის დამაკავშირებელ დერეფანს {n}", indent=True)
        page.add("მივუყვებოდი. ციხიდან გამოქცეულს", short=True)
        page.add("ხელმეორედ უნდა შემებიჯებინა დიდ სამყაროში და ამ", indent=True)
        page.add("სუნმა სიამოვნება მომგვარა.", short=True)
    return page


def test_hard_line_breaks_in_mid_sentence_are_joined() -> None:
    paras, _ = build_paragraphs(_typed_with_breaks(12).lines)
    assert len(paras) == 12
    assert paras[0].text == (
        "აეროპორტის შენობის დამაკავშირებელ დერეფანს 0 მივუყვებოდი. ციხიდან გამოქცეულს"
        " ხელმეორედ უნდა შემებიჯებინა დიდ სამყაროში და ამ სუნმა სიამოვნება მომგვარა."
    )


def test_a_few_short_lines_without_full_stop_still_end_paragraphs() -> None:
    # A missing full stop here and there is a typo, not a habit: keep the breaks.
    paras, _ = build_paragraphs(_typed_with_breaks(3).lines)
    assert len(paras) == 6


def test_greeting_and_speech_after_a_mid_sentence_break_start_paragraphs() -> None:
    page = _typed_with_breaks(12)
    page.add("ძვირფასო მის ვან ანტვერპ,", indent=True, short=True)
    page.add("დიდი მადლობა, დრო რომ დამითმეთ და თქვენს წერილს", indent=True)
    page.add("ვპასუხობ. ასე ვთქვი და", short=True)
    page.add("– რას ამბობ? – მკითხა მან და გაიღიმა.", indent=True, short=True)
    texts = [p.text for p in build_paragraphs(page.lines)[0]]
    assert texts[-3:] == [
        "ძვირფასო მის ვან ანტვერპ,",
        "დიდი მადლობა, დრო რომ დამითმეთ და თქვენს წერილს ვპასუხობ. ასე ვთქვი და",
        "– რას ამბობ? – მკითხა მან და გაიღიმა.",
    ]


def _tall_lines() -> Page:
    page = Page()
    for n in range(12):
        page.add(f"აბზაცი {n} იწყება", indent=True).add("და მთავრდება.", short=True)
    return page


def test_a_word_broken_at_a_line_end_goes_on_however_the_next_line_stands() -> None:
    page = _tall_lines().add("წრეების თანაკვეთა ჯუფდება-", indent=True).add("დობა ეწოდება.", short=True)
    page.lines[-1] = replace(page.lines[-1], y0=page.lines[-1].y0 + 5)
    assert build_paragraphs(page.lines)[0][-1].text.endswith("ეწოდება.")
    assert "ჯუფდება- " not in build_paragraphs(page.lines)[0][-1].text


def test_an_exercise_set_in_from_its_number_is_one_paragraph() -> None:
    page = _tall_lines().add("7.12. მატარებელმა გაიარა გზა.")
    page.add("რამდენ საათში გაივლის იგი დარჩენილ", indent=True).add("მანძილს?", indent=True, short=True)
    texts = [p.text for p in build_paragraphs(page.lines)[0]]
    assert texts[-1] == "7.12. მატარებელმა გაიარა გზა. რამდენ საათში გაივლის იგი დარჩენილ მანძილს?"


def test_a_figures_number_beside_the_text_goes_after_the_paragraph() -> None:
    page = _tall_lines().add("სიმეტრიულია სათავის მიმართ, რადგან", indent=True)
    page.add("ნახ. 56", short=True).add("იგი კენტი ფუნქციაა.", short=True)
    texts = [p.text for p in build_paragraphs(page.lines)[0]]
    assert texts[-2:] == ["სიმეტრიულია სათავის მიმართ, რადგან იგი კენტი ფუნქციაა.", "ნახ. 56"]
