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


def test_footnotes_go_to_the_chapter_end() -> None:
    ch = Chapter(
        title="t",
        paragraphs=[para(0, text=f"ა{footnote_ref(1)}" + "ა" * 50), para(0, S), para(0, text="ბ")],
        footnotes=[Footnote(id=1, label="1", text="შენიშვნა", page=0)],
    )
    parts = split_parts(ch, budget=100)
    assert [len(p.footnotes) for p in parts] == [0, 1]


def test_footnote_links_cross_parts_both_ways() -> None:
    long = Chapter(
        title="t",
        paragraphs=[
            para(0, text=f"ა{footnote_ref(1)}" + "ა" * 30_000),
            *[p for _ in range(4) for p in (para(0, S), para(0, text="ბ" * 30_000))],
        ],
        footnotes=[Footnote(id=1, label="1", text="შენიშვნა", page=0)],
    )
    with zipfile.ZipFile(io.BytesIO(build_epub([long], title="t"))) as z:
        names = sorted(n for n in z.namelist() if "chapter_" in n)
        first, last = z.read(names[0]).decode(), z.read(names[-1]).decode()
    assert len(names) > 1
    assert f'href="{names[-1].removeprefix("EPUB/")}#fn1"' in first
    assert 'href="chapter_001.xhtml#fnref1"' in last and 'id="fn1"' not in first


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
