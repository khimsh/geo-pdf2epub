from __future__ import annotations

import io
import zipfile

from geo_pdf2epub.hyphens import Dehyphenator
from geo_pdf2epub.models import Chapter, Paragraph, ParagraphKind, RawLine
from geo_pdf2epub.epub import build_epub
from geo_pdf2epub.quotes import quote_paragraphs

TEXT_RIGHT = 394.0  # body text's right margin


def q(y: float, x0: float, x1: float, text: str) -> RawLine:
    return RawLine(
        page=0, text=text, x0=x0, y0=y, x1=x1, y1=y + 10, font_size=10.2, font="f"
    )


def kinds(lines: list[RawLine]) -> list[tuple[str, str]]:
    paras = quote_paragraphs(lines, Dehyphenator(), TEXT_RIGHT)
    return [(p.kind.value, p.text) for p in paras]


def test_prose_then_verse_then_attribution() -> None:
    # Like the epigraph of chapter I: justified prose, a poem, a source line.
    lines = [
        q(64, 109, 386, "ამბობენ, რომ განთავისუფლებიდან"),
        q(79, 92, 384, "წლის შემდეგ დაბრუნდა, რათა გა-"),
        q(94, 92, 120, "მოეწვია..."),
        q(109, 109, 315, "„მან, ვინც დათრგუნა სურვილები,"),
        q(124, 109, 318, "და ვინც მოსწყდა ფესვებს“"),
        q(139, 300, 386, "დჰამაპადა (93)"),
    ]
    assert kinds(lines) == [
        ("quote", "ამბობენ, რომ განთავისუფლებიდან წლის შემდეგ დაბრუნდა, რათა გამოეწვია..."),
        ("verse", "„მან, ვინც დათრგუნა სურვილები,\nდა ვინც მოსწყდა ფესვებს“"),
        ("attribution", "დჰამაპადა (93)"),
    ]


def test_verse_with_equal_line_lengths_is_not_prose() -> None:
    # All lines end near the block's right edge, but far from the page margin.
    lines = [
        q(169, 88, 274, "მუდამ კვდებოდა, არასდროს მოკვდა;"),
        q(184, 88, 276, "სულ სრულდებოდა და არ დასრულდა;"),
        q(199, 88, 275, "ბნელის მძულვარე, ნათლით მოსილი,"),
    ]
    assert [k for k, _ in kinds(lines)] == ["verse"]


def test_verse_with_alternating_indents_and_long_line() -> None:
    lines = [
        q(64, 156, 374, "„მცირე არს მათი რიცხვი, ვინც კაცთა შორის"),
        q(79, 142, 246, "მკვდრეთით აღსდგა;"),
        q(94, 156, 386, "მეტნი არიან ისეთები, ვინც სადმე სხვაგან იშვა"),
        q(109, 142, 199, "ხელახლა“."),
        q(138, 264, 394, "ანგუტარა-ნიკაია (I, 35)"),
    ]
    assert [k for k, _ in kinds(lines)] == ["verse", "attribution"]


def test_stanza_gap_starts_new_verse() -> None:
    lines = [
        q(100, 100, 250, "პირველი სტრიქონი,"),
        q(115, 100, 240, "მეორე სტრიქონი."),
        q(145, 100, 260, "მესამე სტრიქონი,"),
        q(160, 100, 230, "მეოთხე."),
    ]
    assert [k for k, _ in kinds(lines)] == ["verse", "verse"]


def test_indented_line_starts_new_prose_paragraph() -> None:
    lines = [
        q(64, 102, 384, "ჰყვებიან, როგორც ჩაეშვა სინათლის მეუფე"),
        q(79, 85, 358, "რომ იგი შეწუხებული იყო..."),
        q(94, 102, 384, "როდესაც პრაჯაპატის შთამომავლებმა"),
        q(109, 85, 136, "ომი გააჩაღეს."),
    ]
    assert kinds(lines) == [
        ("quote", "ჰყვებიან, როგორც ჩაეშვა სინათლის მეუფე რომ იგი შეწუხებული იყო..."),
        ("quote", "როდესაც პრაჯაპატის შთამომავლებმა ომი გააჩაღეს."),
    ]


def test_epub_wraps_quotes_in_blockquote() -> None:
    chapter = Chapter(
        title="თავი I",
        paragraphs=[
            Paragraph("ერთი\nორი", 0, ParagraphKind.VERSE),
            Paragraph("წყარო", 0, ParagraphKind.ATTRIBUTION),
            Paragraph("ტექსტი.", 0),
        ],
    )
    with zipfile.ZipFile(io.BytesIO(build_epub([chapter], title="t"))) as z:
        html = z.read("EPUB/chapter_001.xhtml").decode()
    assert (
        '<blockquote class="epigraph">\n<p class="verse">ერთი<br/>ორი</p>\n'
        '<p class="attribution">წყარო</p>\n</blockquote>\n<p>ტექსტი.</p>'
    ) in html
