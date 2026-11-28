"""Split paragraphs into chapters (milestone 6)."""

from __future__ import annotations

from .models import Chapter, Note, Paragraph


def split_chapters(
    paragraphs: list[Paragraph], default_title: str
) -> tuple[list[Chapter], list[Note]]:
    """Group paragraphs under chapter headings.

    TODO (milestone 6). Signals for a heading:
    - text like "თავი I" / "თავი პირველი" / a lone Roman numeral
    - larger font or centered line (the paragraph stage can mark these
      as ParagraphKind.HEADING using RawLine.font_size / x positions)
    - often at the top of a new page

    Placeholder: the whole book is one chapter.
    """
    return [Chapter(title=default_title, paragraphs=list(paragraphs))], []
