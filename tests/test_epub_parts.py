"""Long chapters are split into several files, preferably at scene breaks."""

from __future__ import annotations

import io
import zipfile

from geo_pdf2epub.epub import build_epub, split_parts
from geo_pdf2epub.models import Chapter, Footnote, Paragraph, ParagraphKind, footnote_ref

T, S, V = ParagraphKind.TEXT, ParagraphKind.SCENE_BREAK, ParagraphKind.VERSE


def para(n: int, kind: ParagraphKind = T, text: str | None = None) -> Paragraph:
    return Paragraph(text if text is not None else "x" * n, 0, kind)


def sizes(parts: list[Chapter]) -> list[list[str]]:
    return [[p.kind.value for p in part.paragraphs] for part in parts]


def test_short_chapter_is_one_part() -> None:
    ch = Chapter(title="t", paragraphs=[para(10), para(10)])
    assert len(split_parts(ch, budget=100)) == 1


def test_cuts_at_scene_break_after_budget() -> None:
    ch = Chapter(title="t", paragraphs=[para(60), para(60), para(0, S), para(60), para(0, S), para(10)])
    parts = split_parts(ch, budget=100)
    assert sizes(parts) == [["text", "text"], ["scene_break", "text", "scene_break", "text"]]
    assert all(part.title == "t" for part in parts)


def test_cuts_at_paragraph_when_no_scene_break() -> None:
    # Past 1.5x the budget (220/150 ratio) any paragraph boundary will do.
    ch = Chapter(title="t", paragraphs=[para(80) for _ in range(5)])
    parts = split_parts(ch, budget=100)
    assert [len(p.paragraphs) for p in parts] == [2, 2, 1]


def test_never_cuts_inside_block_quote() -> None:
    ch = Chapter(title="t", paragraphs=[para(200), para(200, V), para(200, V), para(10)])
    parts = split_parts(ch, budget=100)
    # Cuts only go before a paragraph or scene break, never between verses.
    assert sizes(parts) == [["text", "verse", "verse"], ["text"]]


def test_notes_are_numbered_in_reading_order_across_chapters() -> None:
    # Labels restart per chapter and asterisks repeat; the book numbers them 1, 2, 3.
    chapters = [
        Chapter(
            title="ა",
            paragraphs=[para(0, text=f"ა{footnote_ref(1)} ბ{footnote_ref(2)}")],
            footnotes=[
                Footnote(id=1, label="*", text="პირველი", page=0),
                Footnote(id=2, label="**", text="მეორე", page=0),
            ],
        ),
        Chapter(
            title="ბ",
            paragraphs=[para(0, text=f"გ{footnote_ref(3)}")],
            footnotes=[Footnote(id=3, label="*", text="მესამე", page=1)],
        ),
    ]
    with zipfile.ZipFile(io.BytesIO(build_epub(chapters, title="t"))) as z:
        second = z.read("EPUB/chapter_002.xhtml").decode()
        notes = z.read("EPUB/notes.xhtml").decode()
        opf = z.read("EPUB/content.opf").decode()
    assert 'id="noteref3" href="notes.xhtml#note3"><sup>3</sup></a>' in second
    assert notes.index("პირველი") < notes.index("მეორე") < notes.index("მესამე")
    assert 'href="chapter_002.xhtml#noteref3"' in notes
    spine = opf[opf.index("<spine"):]
    assert spine.index('idref="notes"') > spine.index('idref="chapter_')


def test_note_links_from_a_later_part_of_a_long_chapter() -> None:
    long = Chapter(
        title="t",
        paragraphs=[
            *[p for _ in range(4) for p in (para(0, text="ბ" * 30_000), para(0, S))],
            para(0, text=f"ა{footnote_ref(1)}"),
        ],
        footnotes=[Footnote(id=1, label="1", text="შენიშვნა", page=0)],
    )
    with zipfile.ZipFile(io.BytesIO(build_epub([long], title="t"))) as z:
        names = sorted(n for n in z.namelist() if "chapter_" in n)
        last = z.read(names[-1]).decode()
        notes = z.read("EPUB/notes.xhtml").decode()
    assert len(names) > 1
    assert 'href="notes.xhtml#note1"' in last
    assert f'href="{names[-1].removeprefix("EPUB/")}#noteref1"' in notes


def test_epub_parts_share_one_toc_entry() -> None:
    long = Chapter(
        title="თავი I",
        paragraphs=[p for _ in range(4) for p in (para(0, text="ა" * 30_000), para(0, S))],
    )
    with zipfile.ZipFile(io.BytesIO(build_epub([long], title="t"))) as z:
        names = sorted(n for n in z.namelist() if "chapter_" in n)
        nav = z.read("EPUB/nav.xhtml").decode()
        first, second = z.read(names[0]).decode(), z.read(names[1]).decode()
    assert names[:2] == ["EPUB/chapter_001.xhtml", "EPUB/chapter_001_002.xhtml"]
    assert nav.count("<a ") == 1
    assert "<h1>თავი I</h1>" in first and "<h1>" not in second
