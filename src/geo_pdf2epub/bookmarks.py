"""Chapters from the PDF's bookmarks (its outline).

Word turns heading styles into bookmarks, so a PDF's outline often lists
the chapters even when their titles look like ordinary text on the page.
Bookmarks add chapter starts to those found from the text; they never
remove one.

Not every bookmark is a chapter: "* * *" bookmarks mark scene breaks
(found from the text anyway), and one for the book's own title points at
the title page. Of the rest, the top level with at least two entries is
the chapter level. Each one is matched to its title line on its page.
"""

from __future__ import annotations

import re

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
    chosen = [b for b in rest if b.level == level]
    notes: list[Note] = []
    if bookmarks:
        parts = [f"{len(chosen)} used as chapters"]
        for count, what in (
            (len(scene), "scene breaks (\"* * *\")"),
            (len(named) - len(rest), "the book's title"),
            (len(rest) - len(chosen), "other levels"),
        ):
            if count:
                parts.append(f"{count} ignored: {what}")
        notes.append(
            Note(
                page=bookmarks[0].page,
                kind=NoteKind.HEADING,
                context=f"{len(bookmarks)} bookmarks",
                decision="bookmarks: " + "; ".join(parts),
            )
        )
    return chosen, notes


def find_title_lines(
    lines: list[RawLine], marks: list[Bookmark]
) -> tuple[set[int], list[Note]]:
    """Indexes of the lines where bookmarked chapters start.

    A line matches when its text is the bookmark's title, or the start of
    it (a title wrapped over two lines). The search starts at the top of
    the bookmark's page.
    """
    found: set[int] = set()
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
                Note(
                    page=mark.page,
                    kind=NoteKind.HEADING,
                    context=mark.title,
                    decision="bookmarked chapter title not found on its page: ignored",
                )
            )
            continue
        found.add(hit)
        start = hit + 1
    return found, notes
