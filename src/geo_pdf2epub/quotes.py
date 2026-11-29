"""Epigraphs and quoted passages: blocks set in smaller type than the body.

Inside such a block there can be prose (justified lines, indented first
lines), verse (short lines that keep their line breaks), and a right-aligned
attribution at the end ("დჰამაპადა (93)"). Geometry is measured within the
block, since quotes have their own margins.
"""

from __future__ import annotations

from statistics import median

from .hyphens import Dehyphenator
from .models import Paragraph, ParagraphKind, RawLine

# A line reaching this close to the block's right edge (fraction of its
# width) is a full, justified prose line.
FULL_LINE = 0.04
# Attribution lines start at least this far into the block (fraction of width).
ATTRIBUTION_START = 0.3
# Verse lines may start this far apart (points) and still be one poem
# (some poems alternate indents).
VERSE_X_TOLERANCE = 20.0
# Indent (points) that starts a new prose paragraph inside a quote.
INDENT_MIN = 5.0
# A gap this many times the block's line spacing separates stanzas.
STANZA_GAP = 1.5


def quote_paragraphs(
    lines: list[RawLine], dehyphenator: Dehyphenator, text_right: float
) -> list[Paragraph]:
    """Turn one block of small-type lines into QUOTE / VERSE / ATTRIBUTION paragraphs.

    `text_right` is the body text's right margin. Justified prose in a quote
    reaches it; verse doesn't, even when all its lines are the same length.
    """
    if not lines:
        return []
    left = min(ln.x0 for ln in lines)
    right = max(ln.x1 for ln in lines)
    width = max(right - left, 1.0)
    prose_right = max(right, text_right)
    prose_width = max(prose_right - left, 1.0)
    gaps = [b.y0 - a.y0 for a, b in zip(lines, lines[1:]) if a.page == b.page and b.y0 > a.y0]
    spacing = median(gaps) if gaps else lines[0].font_size * 1.4

    def full(ln: RawLine) -> bool:
        return ln.x1 >= prose_right - FULL_LINE * prose_width

    def right_aligned(ln: RawLine) -> bool:
        # Measured within the block: an attribution ends where the quote does.
        return (
            ln.x0 >= left + ATTRIBUTION_START * width
            and ln.x1 >= right - FULL_LINE * width
        )

    # Attribution: right-aligned lines at the end (not the whole block).
    k = len(lines)
    while k > 1 and right_aligned(lines[k - 1]):
        k -= 1
    body, attribution = lines[:k], lines[k:]
    prose_left = min((ln.x0 for ln in body if full(ln)), default=left)

    paras: list[Paragraph] = []
    verse_x: float | None = None  # x0 of the current poem, while in verse
    prev: RawLine | None = None

    def start(kind: ParagraphKind, ln: RawLine) -> None:
        paras.append(
            Paragraph(
                text=ln.text.strip(), page=ln.page, kind=kind, font_size=ln.font_size, y0=ln.y0
            )
        )

    for i, ln in enumerate(body):
        text = ln.text.strip()
        gap = prev is not None and ln.page == prev.page and ln.y0 - prev.y0 > STANZA_GAP * spacing
        nxt = body[i + 1] if i + 1 < len(body) else None

        if verse_x is not None and not gap and abs(ln.x0 - verse_x) <= VERSE_X_TOLERANCE:
            paras[-1].text += "\n" + text  # next line of the poem
        elif (
            prev is not None
            and paras[-1].kind == ParagraphKind.QUOTE
            and full(prev)
            and not gap
            and ln.x0 - prose_left <= INDENT_MIN
        ):
            paras[-1].text, _ = dehyphenator.join(paras[-1].text, text, ln.page)
        elif full(ln) or (nxt is not None and full(nxt) and nxt.x0 - prose_left <= INDENT_MIN):
            # A justified line, or a short one-line paragraph followed by prose.
            start(ParagraphKind.QUOTE, ln)
            verse_x = None
        elif verse_x is not None and gap:
            start(ParagraphKind.VERSE, ln)  # next stanza
            verse_x = ln.x0
        else:
            start(ParagraphKind.VERSE, ln)
            verse_x = ln.x0
        prev = ln

    for ln in attribution:
        start(ParagraphKind.ATTRIBUTION, ln)
    return paras
