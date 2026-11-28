"""Poems in body-size type, inside the running text."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence

from geo_pdf2epub.epub import build_epub
from geo_pdf2epub.models import Chapter, NoteKind, Paragraph, ParagraphKind, RawLine
from geo_pdf2epub.paragraphs import build_paragraphs
from geo_pdf2epub.verse import open_ending

LEFT, RIGHT, STEP = 36.0, 386.0, 17.7


def page_of(
    rows: Sequence[tuple[float, float, str]], page: int = 0, start: float = 37.0
) -> list[RawLine]:
    """Rows of (x0, x1, text), one line spacing apart."""
    return [
        RawLine(page=page, text=t, x0=x0, y0=start + STEP * k, x1=x1, y1=start + STEP * k + 12,
                font_size=12.0, font="f")
        for k, (x0, x1, t) in enumerate(rows)
    ]


PROSE = [
    (53, RIGHT, "ტექსტი იწყება აქ და გრძელდება მთელ სიგანეზე, როგორც"),
    (36, RIGHT, "ჩვეულებრივ აბზაცში ხდება ხოლმე, ბოლომდე და შემდეგ"),
    (36, 200, "მთავრდება."),
]
RHYME = [
    (53, 225, "შორს, ძალიან შორს, წყალია,"),
    (53, 163, "წყალში კუნძულია,"),
    (53, 173, "კუნძულზე – ტაძარი,"),
    (53, 129, "ტაძარში ჭაა,"),
    (53, 151, "და იმ კვერცხში.."),
]


def kinds(paras: list[Paragraph]) -> list[str]:
    return [p.kind.value for p in paras]


def test_open_ending() -> None:
    assert open_ending("წყალში კუნძულია,")
    assert open_ending("ბილიკს თუ მიაგნებ, სხეულიც მოგყვება და")
    assert open_ending("მოშიშვლებოდა დუნდული სულ მთლად...")
    assert not open_ending("სემმა შუბი შემართა.")
    assert not open_ending("„რა ლამაზია!“")
    assert not open_ending("ფეხსაცმელი.1")  # footnote marker ignored


def test_poem_in_text_keeps_its_lines() -> None:
    paras, notes = build_paragraphs(page_of([*PROSE, *RHYME, *PROSE]))
    assert kinds(paras) == ["text", "poem", "text"]
    assert paras[1].text == "\n".join(t for _, _, t in RHYME)
    assert [n.kind for n in notes] == [NoteKind.VERSE]
    assert notes[0].decision == "poem: 5 lines kept as verse"


def test_one_sentence_paragraphs_are_not_a_poem() -> None:
    # Zelazny: consecutive short paragraphs, each a full sentence.
    short = [
        (53, 232, "მერე ზეცის საყვირები ახმიანდა."),
        (53, 285, "ადამიანთა რიგები ერთმანეთს დაშორდა."),
        (53, 309, "წინ ორმოცდაათი ნახევარღმერთი გამოიჭრა."),
        (53, 166, "სემმა შუბი შემართა."),
    ]
    paras, notes = build_paragraphs(page_of([*PROSE, *short, *PROSE]))
    assert "poem" not in kinds(paras)
    assert notes == []


def test_dialogue_lines_are_not_verse() -> None:
    dialogue = [
        (53, 279, "– რამე მიამბე, – ეუბნება თანამგზავრს,"),
        (53, 187, "– რა? – ეკითხება კაცი,"),
        (53, 215, "– ამ წუთას რაც გახსენდება,"),
    ]
    paras, _ = build_paragraphs(page_of([*PROSE, *dialogue, *PROSE]))
    assert "poem" not in kinds(paras)


def test_trailing_colon_line_is_not_part_of_the_poem() -> None:
    rows = [*PROSE, *RHYME, (53, 232, "ვიბეკე გრძნობს, რომ ეტირება:"), (53, 206, "– იმ კვერცხშია ჩემი გული"), *PROSE]
    paras, _ = build_paragraphs(page_of(rows))
    assert kinds(paras)[1] == "poem"
    assert paras[1].text.endswith("და იმ კვერცხში..")
    assert paras[2].text == "ვიბეკე გრძნობს, რომ ეტირება:"


def test_poem_continues_across_a_page_break() -> None:
    first = page_of([*PROSE, *RHYME[:3]], page=0)
    second = page_of([*RHYME[3:], *PROSE], page=1)
    paras, _ = build_paragraphs(first + second)
    assert kinds(paras) == ["text", "poem", "text"]
    assert paras[1].text.count("\n") == 4


def test_stanza_gap_starts_a_new_stanza_not_a_scene_break() -> None:
    lines = page_of([*PROSE, *RHYME[:3]])
    stanza2 = page_of(RHYME[3:] + [RHYME[0]], start=lines[-1].y0 + 2 * STEP)
    after = page_of(PROSE, start=stanza2[-1].y0 + STEP)
    paras, _ = build_paragraphs(lines + stanza2 + after)
    assert kinds(paras) == ["text", "poem", "poem", "text"]


def test_centered_line_after_poem_is_its_attribution() -> None:
    rows = [*PROSE, *RHYME, (170, 271, "(ციხის სიმღერა)"), *PROSE]
    paras, _ = build_paragraphs(page_of(rows))
    assert kinds(paras) == ["text", "poem", "attribution", "text"]


def test_epub_renders_poem_with_line_breaks() -> None:
    chapter = Chapter(
        title="t",
        paragraphs=[Paragraph("შორს, წყალია,\nწყალში კუნძულია,", 0, ParagraphKind.POEM)],
    )
    with zipfile.ZipFile(io.BytesIO(build_epub([chapter], title="t"))) as z:
        html = z.read("EPUB/chapter_001.xhtml").decode()
    assert '<p class="poem">შორს, წყალია,<br/>წყალში კუნძულია,</p>' in html
