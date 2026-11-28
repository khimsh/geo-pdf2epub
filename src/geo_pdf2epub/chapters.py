"""Split paragraphs into chapters (milestone 6)."""

from __future__ import annotations

from .models import Chapter, Footnote, Note, Paragraph, footnote_ref


def split_chapters(
    paragraphs: list[Paragraph],
    default_title: str,
    footnotes: list[Footnote] | None = None,
) -> tuple[list[Chapter], list[Note]]:
    """Group paragraphs under chapter headings.

    TODO (milestone 6). Signals for a heading:
    - text like "თავი I" / "თავი პირველი" / a lone Roman numeral
    - larger font or centered line (the paragraph stage can mark these
      as ParagraphKind.HEADING using RawLine.font_size / x positions)
    - often at the top of a new page

    Placeholder: the whole book is one chapter.
    """
    chapters = [Chapter(title=default_title, paragraphs=list(paragraphs))]
    attach_footnotes(chapters, footnotes or [])
    return chapters, []


def attach_footnotes(chapters: list[Chapter], footnotes: list[Footnote]) -> None:
    """Give each chapter the footnotes referenced in it (orphans go last)."""
    if not chapters:
        return
    texts = ["\n".join(p.text for p in ch.paragraphs) for ch in chapters]
    for fn in footnotes:
        ref = footnote_ref(fn.id)
        owner = next((ch for ch, t in zip(chapters, texts) if ref in t), chapters[-1])
        owner.footnotes.append(fn)
