"""Chapters from the printed table of contents, and checks on guessed ones."""

from __future__ import annotations

from dataclasses import replace

from geo_pdf2epub.chapters import split_chapters
from geo_pdf2epub.contents import use
from geo_pdf2epub.models import Paragraph, ParagraphKind, RawLine
from geo_pdf2epub.pipeline import convert_lines

H, T = ParagraphKind.HEADING, ParagraphKind.TEXT
LEFT, RIGHT = 36.0, 386.0


def row(page: int, y: float, text: str, x0: float = LEFT, x1: float = RIGHT, size: float = 11) -> RawLine:
    return RawLine(page=page, text=text, x0=x0, y0=y, x1=x1, y1=y + size, font_size=size, font="f")


def body(page: int, y: float = 100) -> list[RawLine]:
    return [row(page, y + 16 * k, "ჩვეულებრივი ტექსტი მთელ სიგანეზე გრძელდება და") for k in range(12)]


def contents(page: int, *entries: tuple[float, str, int]) -> list[RawLine]:
    return [row(page, 40, "სარჩევი", 180, 240)] + [
        row(page, 80 + 16 * k, f"{title} ............ {n}", x) for k, (x, title, n) in enumerate(entries)
    ]


# The printed numbers are two less than the PDF's pages: a cover and a title page.
BOOK = [
    *contents(2, (36, "ზღვა", 2), (47, "ქარი ღამით", 3), (47, "გემის დაბრუნება", 4), (36, "ხმელეთი", 5)),
    row(3, 50, "ზღვა", x1=70), *body(3),
    row(4, 50, "ქარი ღამით", x1=110), *body(4),
    row(5, 50, "გემის", x1=70), row(5, 64, "დაბრუნებანი", x1=120), *body(5),
    row(6, 50, "ხმელეთი", x1=90), *body(6),
]


def test_listed_titles_are_the_chapters_nested_by_indent() -> None:
    result = convert_lines(BOOK, title="წიგნი")
    assert [(c.level, c.title) for c in result.chapters] == [
        (1, "ზღვა"), (2, "ქარი ღამით"), (2, "გემის დაბრუნებანი"), (1, "ხმელეთი"),
    ]


def test_the_printed_list_is_left_out_and_reported() -> None:
    result = convert_lines(BOOK, title="წიგნი")
    assert not any("...." in p.text for c in result.chapters for p in c.paragraphs)
    assert (
        "chapters taken from the printed table of contents: 4 of 4 found (the list itself is left out)"
        in [n.decision for n in result.notes]
    )


def test_a_label_under_a_listed_title_does_not_join_it() -> None:
    lines = sorted([*BOOK, row(3, 66, "იფიქრე", x1=90, size=16)], key=lambda ln: (ln.page, ln.y0))
    assert "ზღვა" in [c.title for c in convert_lines(lines, title="წიგნი").chapters]


def test_headings_the_contents_leave_out_stay_inside_chapters() -> None:
    labels = [row(p, 300, "სავარჯიშო", x1=120, size=16) for p in (3, 6)]
    lines = sorted([*BOOK, *labels], key=lambda ln: (ln.page, ln.y0))
    assert "სავარჯიშო" not in [c.title for c in convert_lines(lines, title="წიგნი").chapters]


def test_contents_that_do_not_fit_the_text_are_not_used() -> None:
    other = [ln for ln in BOOK if ln.page == 2] + [ln for p in range(3, 7) for ln in body(p)]
    assert use(other) == (None, [])


def test_a_number_beside_its_title_belongs_to_it() -> None:
    lines = [
        row(0, 40, "შინაარსი", 180, 240),
        *(ln for k, (n, t) in enumerate([("32.", "რა არის მოძრაობა?"), ("33.", "რა არის ძალა?"),
                                         ("34.", "რა არის სიჩქარე?")])
          for ln in (row(0, 80 + 16 * k, n, 36, 52), row(0, 81 + 16 * k, f"{t} ........ {k + 2}", 60))),
        *(ln for k, (n, t) in enumerate([("32", "რა არის მოძრაობა?"), ("33", "რა არის ძალა?"),
                                         ("34", "რა არის სიჩქარე?")])
          for ln in (row(k + 1, 30, n, 300, 340, size=40), row(k + 1, 74, t, x1=200, size=20), *body(k + 1))),
    ]
    titles = [c.title for c in convert_lines(lines, title="წიგნი").chapters]
    assert titles == ["32. რა არის მოძრაობა?", "33. რა არის ძალა?", "34. რა არის სიჩქარე?"]


def titles(paras: list[Paragraph]) -> list[str]:
    return [c.title for c in split_chapters(paras, default_title="წიგნი")[0]]


def chapter(title: str, text: str = "ტექსტი") -> list[Paragraph]:
    return [Paragraph(title, 0, H, font_size=16), Paragraph(text, 0, T, font_size=11)]


def test_formulas_are_not_headings() -> None:
    paras = [p for t in ("ზღვა", "( ) ( )", "{ }", "( )1", "ქარი", "IV", "12.") for p in chapter(t)]
    chapters, _ = split_chapters(paras, default_title="წიგნი")
    assert [c.title for c in chapters] == ["ზღვა", "ქარი", "IV", "12."]
    assert all(p.kind == T for c in chapters for p in c.paragraphs)


def test_a_repeated_heading_is_a_label() -> None:
    paras = [p for t in ("ზღვა", "სავარჯიშოები", "ქარი", "სავარჯიშოები", "თოვლი", "სავარჯიშოები")
             for p in chapter(t)]
    assert titles(paras) == ["ზღვა", "ქარი", "თოვლი"]


def test_a_label_followed_by_text_is_still_a_label() -> None:
    paras = [p for t in ("§1. ზღვა", "განმარტება. ეს არის", "§2. ქარი", "განმარტება: ის არის", "§3. თოვლი",
                         "განმარტება") for p in chapter(t)]
    assert titles(paras) == ["§1. ზღვა", "§2. ქარი", "§3. თოვლი"]


def test_numbered_titles_may_repeat_in_every_part() -> None:
    paras = [p for _ in range(4) for t in ("მოქმედება პირველი", "I", "II") for p in chapter(t)]
    assert len(titles(paras)) == 12


def test_very_many_very_short_chapters_are_none() -> None:
    names = [f"სიტყვა {a}{b}" for a in "აბგდე" for b in "ვზთიკ"]
    assert titles([p for t in names for p in chapter(t)]) == ["წიგნი"]
    long = "გრძელი ტექსტი " * 30
    assert titles([p for t in names for p in chapter(t, long)]) == names


def test_contents_in_two_columns() -> None:
    names = ["შეკრება", "გამოკლება", "გამრავლება", "გაყოფა", "წილადები", "კუთხეები"]
    lines = [row(0, 40, "სარჩევი", 180, 240)]
    for k, name in enumerate(names):
        x0 = 40 if k < 3 else 240
        lines.append(row(0, 80 + 16 * (k % 3), f"{k + 1}. {name} ........ {k + 2}", x0, x0 + 170))
    for k, name in enumerate(names):
        lines += [row(k + 1, 40, name, size=20), *body(k + 1)]
    chapters = [c.title for c in convert_lines(lines, title="წიგნი").chapters]
    assert chapters == names


def test_a_list_may_add_the_author_and_the_kind_of_piece() -> None:
    entries = [("ნისლები გიორგი ლეონიძე", "ნისლები"), ("თეორია. ეპითეტი", "ეპითეტი"),
               ("თოვლი ვახუშტი კოტეტიშვილი", "თოვლი")]
    lines = [row(0, 40, "შინაარსი", 180, 240)]
    for k, (entry, _) in enumerate(entries):
        lines.append(row(0, 80 + 16 * k, f"{entry} ........ {k + 2}"))
    for k, (_, title) in enumerate(entries):
        lines += [row(k + 1, 40, title, size=20), *body(k + 1)]
    chapters = [c.title for c in convert_lines(lines, title="წიგნი").chapters]
    assert chapters == [title for _, title in entries]


def test_a_title_repeated_as_a_banner_is_not_a_chapter() -> None:
    banners = [row(p, 50, "ხმელეთი", x1=90, size=16) for p in (7, 8)]
    lines = [replace(ln, font_size=16) if ln.y0 == 50 else ln for ln in BOOK]
    lines += [banners[0], *body(7), banners[1], *body(8)]
    made = convert_lines(lines, title="წიგნი").chapters
    assert [c.title for c in made].count("ხმელეთი") == 1
    assert all("ხმელეთი" not in p.text for c in made for p in c.paragraphs)


def test_a_chapter_worded_differently_from_the_list_is_found_by_its_number() -> None:
    lines = [
        *contents(2, (36, "4. მოძრაობა და სიჩქარე", 2), (47, "ქარი ღამით", 3), (47, "გემის დაბრუნება", 4), (36, "ხმელეთი", 5)),
        row(3, 20, "4", 80, 110, 60), row(3, 90, "თავი", 80, 130, 24), row(3, 130, "მოძრაობა და ძალები", 80, 300, 30),
        *body(3, 200), *BOOK[len(contents(2)) + 4 + 1 + 12:],
    ]
    titles = [c.title for c in convert_lines(lines, title="წიგნი").chapters]
    assert "4. თავი. მოძრაობა და ძალები" in titles
