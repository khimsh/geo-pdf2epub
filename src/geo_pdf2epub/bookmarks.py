"""Chapters from the PDF's bookmarks (its outline).

Word turns heading styles into bookmarks, so a PDF's outline often lists
the chapters even when their titles look like ordinary text on the page.
Bookmarks add chapter starts to those found from the text; they never
remove one.

Not every bookmark is a chapter: "* * *" bookmarks mark scene breaks
(found from the text anyway), and one for the book's own title points at
the title page. Of the rest, the top level with at least two entries is
the chapter level, and deeper levels (a play's acts under its title) are
kept for the nested table of contents. Each one is matched to its title
line on its page.
"""

from __future__ import annotations

import re

from .messages import note
from .models import Bookmark, Note, NoteKind, RawLine, is_scene_mark, plain

# A level needs this many bookmarks to be the chapter level.
MIN_CHAPTERS = 2
# A title line may be found this many pages after the bookmark's page.
PAGE_SLACK = 1


def norm(text: str) -> str:
    """Text for comparing titles: no styles, punctuation, case or extra spaces."""
    return " ".join(re.sub(r"[^\w\s]", " ", plain(text)).split()).casefold()


def chapter_bookmarks(
    bookmarks: list[Bookmark], book_title: str | None
) -> tuple[list[Bookmark], list[Note]]:
    """The bookmarks that mark chapters, and a note on what was set aside."""
    title = norm(book_title or "")
    scene = [b for b in bookmarks if is_scene_mark(b.title)]
    named = [b for b in bookmarks if not is_scene_mark(b.title) and norm(b.title)]
    rest = [b for b in named if norm(b.title) != title]
    levels = sorted({b.level for b in rest})
    level = next((lv for lv in levels if sum(b.level == lv for b in rest) >= MIN_CHAPTERS), None)
    chosen = [b for b in rest if level is not None and b.level >= level]
    notes: list[Note] = []
    if bookmarks:
        notes.append(
            note(
                bookmarks[0].page,
                NoteKind.HEADING,
                "bookmarks",
                total=len(bookmarks),
                used=len(chosen),
                scene=len(scene),
                title=len(named) - len(rest),
                other=len(rest) - len(chosen),
            )
        )
    return chosen, notes


def find_title_lines(
    lines: list[RawLine], marks: list[Bookmark]
) -> tuple[dict[int, Bookmark], list[Note]]:
    """Lines where bookmarked chapters start: line index -> its bookmark.

    A line matches when its text is the bookmark's title, or the start of
    it (a title wrapped over two lines). The search starts at the top of
    the bookmark's page.
    """
    found: dict[int, Bookmark] = {}
    notes: list[Note] = []
    start = 0
    for mark in marks:
        target = norm(mark.title)
        hit = None
        for i in range(start, len(lines)):
            line = lines[i]
            if line.page < mark.page:
                continue
            if line.page > mark.page + PAGE_SLACK:
                break
            text = norm(line.text)
            if text and (text == target or (target.startswith(text + " ") and len(text) >= 3)):
                hit = i
                break
        if hit is None:
            notes.append(
                note(mark.page, NoteKind.HEADING, "bookmark.not_found", mark.title)
            )
            continue
        found[hit] = mark
        start = hit + 1
    return _join_split_titles(found), notes


def _join_split_titles(found: dict[int, Bookmark]) -> dict[int, Bookmark]:
    """One bookmark for a title some PDFs bookmark line by line.

    "რომეო" and "და ჯულიეტა": two bookmarks at the same level, on the same
    page, on consecutive lines, are one title on two lines.
    """
    out: dict[int, Bookmark] = {}
    last: int | None = None
    for i in sorted(found):
        mark = found[i]
        prev = out.get(last) if last is not None else None
        if prev is not None and last == i - 1 and prev.level == mark.level and prev.page == mark.page:
            out[last] = Bookmark(prev.level, f"{prev.title} {mark.title}", prev.page)
        else:
            out[i] = mark
        last = i
    return out
