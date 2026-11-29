"""Split paragraphs into chapters (milestone 6)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection

from .bookmarks import norm
from .models import (
    Chapter,
    Footnote,
    Note,
    NoteKind,
    Paragraph,
    ParagraphKind,
    footnote_ref,
    is_chapter_text,
    plain,
)

def _chapter_size(headings: list[Paragraph]) -> float | None:
    """The heading font size that repeats most: the chapter level.

    A size seen only once is a title page or a one-off, not a chapter level.
    Ties go to the larger size (chapters outrank sections).
    """
    sizes = Counter(round(p.font_size, 1) for p in headings)
    repeated = [(n, size) for size, n in sizes.items() if n >= 2]
    return max(repeated)[1] if repeated else None


def split_chapters(
    paragraphs: list[Paragraph],
    default_title: str,
    footnotes: list[Footnote] | None = None,
    bookmarked: Collection[str] = (),
) -> tuple[list[Chapter], list[Note]]:
    """Group paragraphs under chapter headings.

    A HEADING paragraph starts a chapter when it has the chapter font size
    (see `_chapter_size`), chapter-like text ("თავი I"), or is a title in
    `bookmarked` (compared with `bookmarks.norm`). Other headings
    stay inside their chapter, except a subtitle right under the chapter
    heading, which joins its title ("თავი I. ბოცვრის სოროში"). Paragraphs
    before the first chapter (a title page, a dedication) become an opening
    section named `default_title`. Scene breaks right after a heading are
    dropped.
    """
    headings = [p for p in paragraphs if p.kind == ParagraphKind.HEADING]
    level = _chapter_size(headings)
    marked = {norm(t) for t in bookmarked}
    notes: list[Note] = []

    def starts_chapter(p: Paragraph) -> bool:
        if p.kind != ParagraphKind.HEADING:
            return False
        by_size = level is not None and abs(p.font_size - level) < 0.3
        by_text = is_chapter_text(p.text) or norm(p.text) in marked
        if by_size and not by_text:
            notes.append(
                Note(
                    page=p.page,
                    kind=NoteKind.HEADING,
                    context=plain(p.text),
                    decision=f"chapter: same size as other chapter headings ({level}pt)",
                )
            )
        return by_size or by_text

    chapters: list[Chapter] = []
    front: list[Paragraph] = []
    for p in paragraphs:
        text = " ".join(plain(p.text).split())
        current = chapters[-1].paragraphs if chapters else front
        subtitle = (
            p.kind == ParagraphKind.HEADING and chapters and not current and not is_chapter_text(text)
        )
        if subtitle:
            chapters[-1].title = f"{chapters[-1].title.rstrip('.')}. {text}"
            continue
        if starts_chapter(p):
            chapters.append(Chapter(title=text))
            continue
        if p.kind == ParagraphKind.SCENE_BREAK and not current:
            continue  # nothing to separate yet
        if p.kind == ParagraphKind.HEADING:
            notes.append(
                Note(
                    page=p.page,
                    kind=NoteKind.HEADING,
                    context=plain(p.text),
                    decision="heading kept inside "
                    + ("the opening section" if not chapters else "its chapter"),
                )
            )
        current.append(p)

    if not chapters:
        if paragraphs:
            notes.append(
                Note(
                    page=paragraphs[0].page,
                    kind=NoteKind.HEADING,
                    context=default_title,
                    decision="no chapter headings found: the book is one chapter",
                )
            )
        chapters = [Chapter(title=default_title, paragraphs=front)]
    elif front:
        chapters.insert(0, Chapter(title=default_title, paragraphs=front))

    attach_footnotes(chapters, footnotes or [])
    return chapters, notes


def attach_footnotes(chapters: list[Chapter], footnotes: list[Footnote]) -> None:
    """Give each chapter the footnotes referenced in it (orphans go last)."""
    if not chapters:
        return
    texts = ["\n".join(p.text for p in ch.paragraphs) for ch in chapters]
    for fn in footnotes:
        ref = footnote_ref(fn.id)
        owner = next((ch for ch, t in zip(chapters, texts) if ref in t), chapters[-1])
        owner.footnotes.append(fn)
