"""Chapter titles set in bold body-size type (Alice: "თავი I", 12pt, body 11pt)."""

from __future__ import annotations

from geo_pdf2epub.chapters import split_chapters
from geo_pdf2epub.models import RawLine
from geo_pdf2epub.paragraphs import build_paragraphs

LEFT, RIGHT, STEP = 36.0, 386.0, 16.2


def row(page: int, y: float, text: str, x0: float = LEFT, x1: float = RIGHT,
        size: float = 11.0, bold: bool = False) -> RawLine:
    return RawLine(page=page, text=text, x0=x0, y0=y, x1=x1, y1=y + size, font_size=size,
                   font="f", bold=bold)


def body(page: int, start: float, n: int) -> list[RawLine]:
    lines = [row(page, start, "ტექსტი იწყება აქ და გრძელდება მთელ სიგანეზე,", x0=53)]
    lines += [row(page, start + STEP * k, "როგორც ჩვეულებრივ აბზაცში ხდება ხოლმე, ბოლომდე")
              for k in range(1, n - 1)]
    return lines + [row(page, start + STEP * (n - 1), "და მთავრდება.", x1=200)]


def chapter_page(page: int, number: str, subtitle: str) -> list[RawLine]:
    return [
        row(page, 36.7, f"თავი {number}", x0=53, x1=226, size=12.0, bold=True),
        row(page, 56.4, subtitle, x0=53, x1=252, size=12.0),
        *body(page, 89.0, 20),
    ]


def test_bold_chapter_titles_start_chapters_with_their_subtitles() -> None:
    lines = [*body(0, 37, 25), *chapter_page(1, "I", "ბოცვრის სოროში"),
             *chapter_page(2, "II", "ცრემლის გუბე")]
    paras, _ = build_paragraphs(lines)
    chapters, _ = split_chapters(paras, default_title="ალისა")
    assert [ch.title for ch in chapters] == [
        "ალისა", "თავი I. ბოცვრის სოროში", "თავი II. ცრემლის გუბე"
    ]
    assert all(p.kind.value == "text" for ch in chapters for p in ch.paragraphs)


def test_bold_chapter_words_inside_the_text_are_not_a_title() -> None:
    # Same words in bold, but in the middle of running text: no gap above.
    lines = body(0, 37, 10)
    lines.append(row(0, lines[-1].y0 + STEP, "თავი II", x0=53, x1=120, bold=True))
    lines += body(0, lines[-1].y0 + STEP, 10)
    paras, _ = build_paragraphs(lines)
    assert "heading" not in [p.kind.value for p in paras]


def plain_page(page: int, number: str, subtitle: str | None = None) -> list[RawLine]:
    """Nicholas Nickleby: "თავი მეორე" in body type, centered at the page top."""
    lines = [row(page, 36.7, f"თავი {number}", x0=170, x1=270)]
    if subtitle:
        lines.append(row(page, 56.4, subtitle, x0=140, x1=300))
    return lines + body(page, 89.0, 20)


def test_plain_numbered_chapter_titles_start_chapters() -> None:
    lines = [*body(0, 37, 25), *plain_page(1, "პირველი", "დანარჩენი თავების შესავალი"),
             *plain_page(2, "ოცდამეერთე")]
    # Mid-page, indented like a paragraph, no gap above (chapter 45).
    lines.append(row(2, lines[-1].y0 + STEP, "თავი ორმოცდამეხუთე", x0=53, x1=180))
    lines += body(2, lines[-1].y0 + STEP, 5)
    paras, _ = build_paragraphs(lines)
    chapters, _ = split_chapters(paras, default_title="ნიკოლას ნიკლბი")
    assert [ch.title for ch in chapters] == [
        "ნიკოლას ნიკლბი", "თავი პირველი. დანარჩენი თავების შესავალი",
        "თავი ოცდამეერთე", "თავი ორმოცდამეხუთე",
    ]


def test_plain_thavi_without_a_numeral_is_text() -> None:
    lines = body(0, 37, 10)
    lines.append(row(0, lines[-1].y0 + STEP, "თავი მოიკლა", x0=53, x1=150))
    lines.append(row(0, lines[-1].y0 + STEP, "თავი მეორე იყო", x0=53, x1=170))
    lines += body(0, lines[-1].y0 + STEP, 10)
    paras, _ = build_paragraphs(lines)
    assert "heading" not in [p.kind.value for p in paras]



def test_long_passage_in_large_type_is_an_epigraph_with_its_source() -> None:
    # Correspondent: a centered 14pt passage, its source in body type under it.
    passage = [
        "ის, რაც საკუთარ თავს მოვუტანე, მხოლოდ ჩემია, თუმცა,",
        "სულის სიმშვიდეს დიდად ვერ უწოდებს ადამიანი ჩვენი უმრავლე-",
        "სობა თითქოს არ ცხოვრობს დრამატულად, მაგრამ საბოლოოდ,",
        "მაინც აღმოჩნდება, რომ ბევრ თავისებურებას და სულიერ ომს გა-",
    ]
    lines = [row(1, 255 + 21 * k, t, x0=40 + 25 * (k == 0), x1=380, size=14.0)
             for k, t in enumerate(passage)]
    lines.append(row(1, 339, "დაურჩა.", x0=188, x1=237, size=14.0))
    lines.append(row(1, 378, "ჯოან დიდიონი,", x0=184, x1=257))
    lines.append(row(1, 396, "„დილით, სამოცი წლის შემდეგ,“", x0=145, x1=297))
    paras, _ = build_paragraphs([*body(0, 37, 25), *lines, *body(2, 37, 25)])
    kinds = [(p.kind.value, p.text[:12]) for p in paras if p.page == 1]
    assert kinds == [
        ("quote", "ის, რაც საკუ"), ("attribution", "ჯოან დიდიონი"), ("attribution", "„დილით, სამო"),
    ]
    assert "უმრავლესობა" in paras[[p.page for p in paras].index(1)].text
