from __future__ import annotations

from geo_pdf2epub.chapters import split_chapters
from geo_pdf2epub.models import Footnote, NoteKind, Paragraph, ParagraphKind, footnote_ref

H, T, S = ParagraphKind.HEADING, ParagraphKind.TEXT, ParagraphKind.SCENE_BREAK


def p(text: str, kind: ParagraphKind = T, size: float = 12.0, page: int = 0) -> Paragraph:
    return Paragraph(text=text, page=page, kind=kind, font_size=size)


def outline(paragraphs: list[Paragraph]) -> list[tuple[str, list[str]]]:
    chapters, _ = split_chapters(paragraphs, default_title="წიგნი")
    return [(ch.title, [x.text for x in ch.paragraphs]) for ch in chapters]


def test_splits_at_chapter_headings_and_keeps_front_matter() -> None:
    paras = [
        p("როჯერ ზელაზნი", H, 18),
        p("სინათლის მეუფე", H, 48),
        p("თარგმნა გიორგი ხარაიშვილმა"),
        p("თავი I", H, 22.2),
        p("ამბობენ, რომ..."),
        p("თავი II", H, 22.2),
        p("ისინი..."),
    ]
    assert outline(paras) == [
        ("წიგნი", ["როჯერ ზელაზნი", "სინათლის მეუფე", "თარგმნა გიორგი ხარაიშვილმა"]),
        ("თავი I", ["ამბობენ, რომ..."]),
        ("თავი II", ["ისინი..."]),
    ]


def test_chapter_by_repeated_size_without_chapter_words() -> None:
    paras = [p("ზღვა", H, 20), p("ა"), p("ქარი", H, 20), p("ბ")]
    chapters, notes = split_chapters(paras, default_title="წიგნი")
    assert [ch.title for ch in chapters] == ["ზღვა", "ქარი"]
    assert [n.kind for n in notes] == [NoteKind.HEADING, NoteKind.HEADING]


def test_chapter_by_text_even_if_size_is_unique() -> None:
    assert outline([p("ეპილოგი", H, 16), p("ბოლო.")]) == [("ეპილოგი", ["ბოლო."])]


def test_smaller_heading_stays_inside_chapter() -> None:
    paras = [
        p("თავი I", H, 22),
        p("ა"),
        p("ქვესათაური", H, 15),
        p("ბ"),
        p("თავი II", H, 22),
    ]
    chapters, notes = split_chapters(paras, default_title="წიგნი")
    assert [x.text for x in chapters[0].paragraphs] == ["ა", "ქვესათაური", "ბ"]
    assert notes[0].decision == "heading kept inside its chapter"


def test_no_headings_means_one_chapter_with_note() -> None:
    chapters, notes = split_chapters([p("ა"), p("", S), p("ბ")], default_title="წიგნი")
    assert [(ch.title, len(ch.paragraphs)) for ch in chapters] == [("წიგნი", 3)]
    assert notes[0].decision == "no chapter headings found: the book is one chapter"


def test_scene_break_right_after_heading_is_dropped() -> None:
    assert outline([p("თავი I", H, 22), p("", S), p("ა")]) == [("თავი I", ["ა"])]


def test_body_text_starting_with_tavi_is_not_a_chapter() -> None:
    # "თავი" also means "head": only headings (larger font) can be chapters.
    assert outline([p("თავი დაუქნია და გაიღიმა.")]) == [
        ("წიგნი", ["თავი დაუქნია და გაიღიმა."])
    ]


def test_footnotes_go_to_the_chapter_that_references_them() -> None:
    paras = [
        p("თავი I", H, 22),
        p("ა"),
        p("თავი II", H, 22),
        p(f"ბ{footnote_ref(1)}"),
    ]
    fn = Footnote(id=1, label="1", text="შენიშვნა", page=5)
    chapters, _ = split_chapters(paras, default_title="წიგნი", footnotes=[fn])
    assert [len(ch.footnotes) for ch in chapters] == [0, 1]



def test_footnote_marked_in_a_heading_stays_with_its_chapter() -> None:
    # Julius Caesar: "სურათი I" / "რომი. ბრუტოსის ხილის ბაღი" with note 71.
    paras = [
        p("სურათი I", H, 18),
        p(f"რომი. ბრუტოსის ხილის ბაღი{footnote_ref(1)}", H, 14),
        p("ა"),
        p("სურათი II", H, 18),
        p("ბ"),
    ]
    fn = Footnote(id=1, label="71", text="შენიშვნა", page=5)
    chapters, _ = split_chapters(paras, default_title="წიგნი", footnotes=[fn])
    assert chapters[0].title == "სურათი I. რომი. ბრუტოსის ხილის ბაღი"
    assert [len(ch.footnotes) for ch in chapters] == [1, 0]

def test_subtitle_under_chapter_heading_joins_the_title() -> None:
    # Alice: "თავი I" then "ბოცვრის სოროში", both 12pt like every chapter.
    paras = [
        p("თავი I", H, 12.0),
        p("ბოცვრის სოროში", H, 12.0),
        p("ალისა..."),
        p("თავი  II", H, 12.0),
        p("ცრემლის გუბე", H, 12.0),
        p("ოჰ!"),
    ]
    assert outline(paras) == [
        ("თავი I. ბოცვრის სოროში", ["ალისა..."]),
        ("თავი II. ცრემლის გუბე", ["ოჰ!"]),
    ]
