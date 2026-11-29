"""The nested table of contents: parts and chapters, plays, acts and scenes."""

from __future__ import annotations

import io
import re
import zipfile

from geo_pdf2epub.bookmarks import _join_split_titles
from geo_pdf2epub.chapters import split_chapters
from geo_pdf2epub.clean import _runs_on
from geo_pdf2epub.epub import build_epub
from geo_pdf2epub.models import Bookmark, Chapter, Paragraph, ParagraphKind

H, T = ParagraphKind.HEADING, ParagraphKind.TEXT


def outline(paras: list[Paragraph], bookmarks: dict[str, int] | None = None) -> list[str]:
    chapters, _ = split_chapters(paras, default_title="წიგნი", bookmark_levels=bookmarks)
    return ["  " * (c.level - 1) + c.title for c in chapters]


def test_parts_hold_chapters() -> None:
    paras = [Paragraph("ნაწილი პირველი", 0, H), Paragraph("თავი I", 0, H), Paragraph("ა", 0, T),
             Paragraph("თავი II", 1, H), Paragraph("ბ", 1, T),
             Paragraph("ნაწილი მეორე", 2, H), Paragraph("თავი III", 2, H), Paragraph("გ", 2, T)]
    assert outline(paras) == ["ნაწილი პირველი", "  თავი I", "  თავი II", "ნაწილი მეორე", "  თავი III"]


def test_chapters_alone_stay_flat() -> None:
    paras = [Paragraph("ტექსტი", 0, T), Paragraph("თავი I", 1, H), Paragraph("ა", 1, T),
             Paragraph("თავი II", 2, H), Paragraph("ბ", 2, T)]
    assert outline(paras) == ["წიგნი", "თავი I", "თავი II"]


def test_plays_acts_and_scenes_from_bookmarks_and_titles() -> None:
    # Bookmarks: plays at 1, acts at 2; scenes are only in the text.
    marks = {"ჰამლეტი": 1, "მოქმედება პირველი": 2, "მაკბეტი": 1}
    paras = [Paragraph("ჰამლეტი", 0, H), Paragraph("მოქმედნი პირნი", 0, T),
             Paragraph("მოქმედება პირველი", 1, H), Paragraph("სურათი I", 1, H), Paragraph("ა", 1, T),
             Paragraph("სურათი II", 2, H), Paragraph("ბ", 2, T),
             Paragraph("მაკბეტი", 3, H), Paragraph("გ", 3, T)]
    assert outline(paras, marks) == [
        "ჰამლეტი", "  მოქმედება პირველი", "    სურათი I", "    სურათი II", "მაკბეტი",
    ]


def test_title_split_over_two_lines_is_one_chapter() -> None:
    marks = {"რომეო და ჯულიეტა": 1}
    paras = [Paragraph("რომეო", 0, H), Paragraph("და ჯულიეტა", 0, H), Paragraph("ა", 0, T)]
    assert outline(paras, marks) == ["რომეო და ჯულიეტა"]


def test_bookmarks_set_line_by_line_are_joined() -> None:
    found = {10: Bookmark(1, "რომეო", 5), 11: Bookmark(1, "და ჯულიეტა", 5), 30: Bookmark(2, "პროლოგი", 6)}
    assert _join_split_titles(found) == {10: Bookmark(1, "რომეო და ჯულიეტა", 5), 30: Bookmark(2, "პროლოგი", 6)}


def test_epub_nav_is_nested_and_empty_acts_get_no_file() -> None:
    chapters = [
        Chapter("ჰამლეტი", [Paragraph("მოქმედნი პირნი", 0)], level=1),
        Chapter("მოქმედება პირველი", [], level=2),
        Chapter("სურათი I", [Paragraph("ა", 0)], level=3),
        Chapter("სურათი II", [Paragraph("ბ", 0)], level=3),
        Chapter("მაკბეტი", [Paragraph("გ", 0)], level=1),
    ]
    with zipfile.ZipFile(io.BytesIO(build_epub(chapters, title="ტრაგედიები"))) as z:
        nav = z.read("EPUB/nav.xhtml").decode()
        names = sorted(n for n in z.namelist() if "chapter_" in n)
        scene = z.read("EPUB/chapter_003.xhtml").decode()
    assert names == ["EPUB/chapter_001.xhtml", "EPUB/chapter_003.xhtml",
                     "EPUB/chapter_004.xhtml", "EPUB/chapter_005.xhtml"]
    flat = re.sub(r"\s+", "", nav)
    assert ('<li><ahref="chapter_001.xhtml">ჰამლეტი</a><ol><li><ahref="chapter_003.xhtml">მოქმედებაპირველი'
            '</a><ol><li><ahref="chapter_003.xhtml">სურათიI</a></li>') in flat
    assert '<h1 class="part">მოქმედება პირველი</h1>\n<h1>სურათი I</h1>' in scene


def test_running_headers_repeat_on_most_nearby_pages() -> None:
    assert _runs_on(list(range(10, 40)))  # every page
    assert _runs_on(list(range(10, 40, 2)))  # every other page (left or right)
    assert not _runs_on([7, 204, 528, 682])  # "მოქმედება პირველი" in each play
    assert not _runs_on([25, 26, 40, 61, 62, 90, 120, 150, 151, 180])  # "ჰამლეტ:" at some page tops
    assert not _runs_on([0, 1, 2], least=5)  # a long book wants more than three
