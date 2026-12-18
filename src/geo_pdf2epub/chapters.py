"""Split paragraphs into chapters (milestone 6)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from .bookmarks import norm
from .messages import note
from .models import (
    FOOTNOTE_REF,
    Chapter,
    Footnote,
    Note,
    NoteKind,
    Paragraph,
    ParagraphKind,
    footnote_ref,
    is_chapter_text,
    plain,
    without_bold,
)

def _chapter_size(headings: list[Paragraph]) -> float | None:
    """The heading font size that repeats most: the chapter level.

    A size seen only once is a title page or a one-off, not a chapter level.
    Ties go to the larger size (chapters outrank sections).
    """
    sizes = Counter(round(p.font_size, 1) for p in headings)
    repeated = [(n, size) for size, n in sizes.items() if n >= 2]
    return max(repeated)[1] if repeated else None


# Title words by depth: a book holds parts (or a play acts), which hold
# chapters (or scenes). "მოქმედება მეორე", "პირველი სურათი".
_RANKS = (
    re.compile(r"წიგნი"),
    re.compile(r"ნაწილი|მოქმედება|აქტი"),
    re.compile(r"თავი|სურათი|სცენა|სანახავი"),
)


def _rank(title: str) -> int | None:
    """Depth by the title's word: 0 book, 1 part or act, 2 chapter or scene."""
    if not is_chapter_text(title.split(".")[0]):
        return None
    head = " ".join(title.split()[:2])
    return next((r for r, pattern in enumerate(_RANKS) if pattern.search(head)), None)


@dataclass(frozen=True, slots=True)
class _Key:
    bookmark: int | None  # bookmark level, if the title is bookmarked
    rank: int | None  # depth by title word (`_rank`)


def _levels(keys: list[_Key]) -> list[int]:
    """Table-of-contents levels (1 = top) for chapters in order.

    Bookmark levels and title words are put on one scale: where bookmarked
    titles have a title word too, the most common difference lines them up
    (a play's "მოქმედება პირველი" is a level-2 bookmark, so its scenes go
    to 3). A title with neither sits with the last titled chapter before
    it. Then a chapter nests under the nearest earlier one that is higher.
    """
    shifts = Counter(k.bookmark - k.rank for k in keys if k.bookmark is not None and k.rank is not None)
    shift = shifts.most_common(1)[0][0] if shifts else 0
    depth: list[float | None] = [
        k.bookmark if k.bookmark is not None else (k.rank + shift if k.rank is not None else None)
        for k in keys
    ]
    known = [d for d in depth if d is not None]
    last = min(known) if known else 0.0
    filled: list[float] = []
    for d, k in zip(depth, keys):
        if d is None:
            d = last
        elif k.bookmark is None:
            last = d  # a titled chapter; untitled ones after it sit beside it
        filled.append(d)
    out: list[int] = []
    stack: list[float] = []
    for d in filled:
        while stack and stack[-1] >= d:
            stack.pop()
        stack.append(d)
        out.append(len(stack))
    return out


def split_chapters(
    paragraphs: list[Paragraph],
    default_title: str,
    footnotes: list[Footnote] | None = None,
    bookmark_levels: Mapping[str, int] | None = None,
) -> tuple[list[Chapter], list[Note]]:
    """Group paragraphs under chapter headings.

    A HEADING paragraph starts a chapter when it has the chapter font size
    (see `_chapter_size`), chapter-like text ("თავი I"), or is a title in
    `bookmark_levels` (title -> bookmark level). Other headings
    stay inside their chapter, except a subtitle right under the chapter
    heading, which joins its title ("თავი I. ბოცვრის სოროში"). Paragraphs
    before the first chapter (a title page, a dedication) become an opening
    section named `default_title`. Scene breaks right after a heading are
    dropped. Each chapter gets its level in the table of contents (see
    `_levels`); an act right before its first scene is an empty chapter.
    """
    headings = [p for p in paragraphs if p.kind == ParagraphKind.HEADING]
    level = _chapter_size(headings)
    marked = {norm(t): lv for t, lv in (bookmark_levels or {}).items()}
    notes: list[Note] = []

    def starts_chapter(p: Paragraph) -> bool:
        if p.kind != ParagraphKind.HEADING:
            return False
        by_size = level is not None and abs(p.font_size - level) < 0.3
        by_text = is_chapter_text(p.text) or norm(p.text) in marked
        if by_size and not by_text:
            notes.append(
                note(p.page, NoteKind.HEADING, "chapter.by_size", plain(p.text), size=level)
            )
        return by_size or by_text

    chapters: list[Chapter] = []
    keys: list[_Key] = []  # how deep each chapter sits, from bookmarks and title words
    front: list[Paragraph] = []
    for p in paragraphs:
        # The title for the table of contents: no footnote marks ("ბაღი71").
        text = " ".join(FOOTNOTE_REF.sub("", plain(p.text)).split())
        styled = " ".join(without_bold(p.text).split())
        current = chapters[-1].paragraphs if chapters else front
        if p.kind == ParagraphKind.HEADING and chapters and not current:
            # The rest of a bookmarked title printed on two lines: "რომეო" /
            # "და ჯულიეტა" for the bookmark "რომეო და ჯულიეტა".
            joined = norm(f"{chapters[-1].title} {text}")
            if any(t == joined or t.startswith(joined + " ") for t in marked):
                chapters[-1].title = f"{chapters[-1].title} {text}"
                chapters[-1].heading = f"{chapters[-1].heading} {styled}"
                keys[-1] = _Key(marked.get(joined, keys[-1].bookmark), keys[-1].rank)
                continue
        subtitle = (
            p.kind == ParagraphKind.HEADING
            and chapters
            and not current
            and not is_chapter_text(text)
            and norm(text) not in marked
        )
        if subtitle:
            chapters[-1].title = f"{chapters[-1].title.rstrip('.')}. {text}"
            chapters[-1].heading = f"{chapters[-1].heading.rstrip('.')}. {styled}"
            continue
        if starts_chapter(p):
            chapters.append(Chapter(title=text, heading=styled))
            keys.append(_Key(marked.get(norm(text)), _rank(text)))
            continue
        if p.kind == ParagraphKind.SCENE_BREAK and not current:
            continue  # nothing to separate yet
        if p.kind == ParagraphKind.HEADING:
            notes.append(
                note(
                    p.page,
                    NoteKind.HEADING,
                    "heading.in_chapter" if chapters else "heading.in_opening",
                    plain(p.text),
                )
            )
        current.append(p)

    if not chapters:
        if paragraphs:
            notes.append(
                note(paragraphs[0].page, NoteKind.HEADING, "chapters.none", default_title)
            )
        chapters = [Chapter(title=default_title, paragraphs=front)]
    else:
        for chapter, lv in zip(chapters, _levels(keys)):
            chapter.level = lv
        if front:
            chapters.insert(0, Chapter(title=default_title, paragraphs=front))

    attach_footnotes(chapters, footnotes or [])
    return chapters, notes


def attach_footnotes(chapters: list[Chapter], footnotes: list[Footnote]) -> None:
    """Give each chapter the footnotes referenced in it (orphans go last)."""
    if not chapters:
        return
    # A heading can carry a mark too: a play's scene location with its note.
    texts = ["\n".join([ch.heading or "", *(p.text for p in ch.paragraphs)]) for ch in chapters]
    for fn in footnotes:
        ref = footnote_ref(fn.id)
        owner = next((ch for ch, t in zip(chapters, texts) if ref in t), chapters[-1])
        owner.footnotes.append(fn)
