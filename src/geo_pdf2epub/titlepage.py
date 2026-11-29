"""A clean title page made from the metadata, in place of the PDF's own.

A PDF's title page rarely survives as text: a WordArt title is pictures,
and what's left is credit lines and a publisher's logo in odd places. The
EPUB gets a generated title page instead (epub.py renders it), and the
PDF's title page is dropped when it holds nothing else: only the title,
the author, credit lines and pictures. A dedication or an epigraph on
the first pages is kept. When the story starts on the title page, only
the title, author and credits at the very start of the book go.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

from .bookmarks import norm
from .metadata import Metadata, is_credit
from .models import Chapter, Note, NoteKind, Paragraph, ParagraphKind

# The PDF's title page is among the first pages of the book.
WITHIN_PAGES = 3


def drop_pdf_title_page(
    chapters: list[Chapter], meta: Metadata
) -> tuple[list[Chapter], list[Note]]:
    """Chapters without the PDF's title page(s); an emptied opening section goes."""
    if not chapters or not chapters[0].paragraphs:
        return chapters, []
    first = chapters[0]
    start = first.paragraphs[0].page
    names = {norm(v) for v in (meta.title, meta.author) if v}

    def known(p: Paragraph) -> bool:
        return norm(p.text) in names or is_credit(p.text)

    by_page: dict[int, list[Paragraph]] = defaultdict(list)
    for p in first.paragraphs:
        if p.page < start + WITHIN_PAGES:
            by_page[p.page].append(p)
    title_pages = {
        page
        for page, paras in by_page.items()
        if any(known(p) for p in paras)
        and all(known(p) or p.kind in (ParagraphKind.IMAGE, ParagraphKind.SCENE_BREAK) for p in paras)
    }
    kept = [p for p in first.paragraphs if p.page not in title_pages]
    lead = 0  # title, author and credits opening the book (on a shared page)
    while lead < len(kept) and kept[lead].page < start + WITHIN_PAGES and known(kept[lead]):
        lead += 1
    kept = kept[lead:]
    if not title_pages and not lead:
        return chapters, []
    while kept and kept[0].kind == ParagraphKind.SCENE_BREAK:
        kept.pop(0)
    dropped = len(first.paragraphs) - len(kept)
    notes = [
        Note(
            page=min(title_pages) if title_pages else start,
            kind=NoteKind.METADATA,
            context=f"{dropped} paragraph(s)",
            decision="PDF title page replaced by a generated one (--no-title-page keeps it)",
        )
    ]
    rest = chapters[1:]
    if kept or not rest:
        rest = [replace(first, paragraphs=kept), *rest]
    return rest, notes
