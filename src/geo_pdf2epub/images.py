"""Pictures: which ones belong in the book, and where they go in the text.

A PDF places pictures at fixed spots on the page; an EPUB reflows, so a
picture becomes a block between paragraphs. Three steps:

1. `select` drops what isn't an illustration: tiny pieces (ornaments, the
   letters of a WordArt title), a picture repeated on many pages (page
   decoration, a watermark), and a picture with text printed over it (a
   page background).
2. `close_gaps` moves the text below each picture up, so the hole the
   picture leaves isn't read as a scene break and a paragraph that runs
   around it stays one paragraph. It returns where each picture now sits.
3. `place` puts each picture after the paragraph that starts above it:
   a paragraph interrupted by a picture is kept whole, picture after it.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from statistics import median

from .models import Note, NoteKind, PageImage, Paragraph, ParagraphKind, RawLine

# Pictures smaller than this (points, either side) are ornaments or lettering.
MIN_SIZE = 40.0
# The same picture on this many pages is page decoration.
MAX_REPEATS = 3
# This many text lines inside a picture's box: it's a background.
BACKGROUND_LINES = 2
# Shown at full text width when wider than this share of it.
FULL_WIDTH = 0.9


def select(images: list[PageImage], lines: list[RawLine]) -> tuple[list[PageImage], list[Note]]:
    """Keep the pictures that are illustrations; notes say what was dropped."""
    pages: dict[int, set[int]] = defaultdict(set)
    for img in images:
        pages[img.key].add(img.page)
    by_page: dict[int, list[RawLine]] = defaultdict(list)
    for line in lines:
        by_page[line.page].append(line)

    kept: list[PageImage] = []
    notes: list[Note] = []
    small: dict[int, int] = defaultdict(int)  # page -> small pictures dropped
    repeated: set[int] = set()
    for img in images:
        if min(img.width, img.height) < MIN_SIZE:
            small[img.page] += 1
        elif len(pages[img.key]) >= MAX_REPEATS:
            if img.key not in repeated:
                repeated.add(img.key)
                notes.append(_note(img, f"picture on {len(pages[img.key])} pages: page decoration, left out"))
        elif sum(_inside(ln, img) for ln in by_page[img.page]) >= BACKGROUND_LINES:
            notes.append(_note(img, "text printed over the picture: page background, left out"))
        else:
            kept.append(img)
    for page, count in sorted(small.items()):
        notes.append(
            Note(
                page=page,
                kind=NoteKind.IMAGE,
                context=f"{count} picture(s)",
                decision=f"smaller than {MIN_SIZE:.0f}pt: ornaments or lettering, left out",
            )
        )
    return kept, notes


def _note(img: PageImage, decision: str) -> Note:
    size = f"{img.width:.0f}×{img.height:.0f}pt"
    return Note(page=img.page, kind=NoteKind.IMAGE, context=f"{img.name} {size}", decision=decision)


def _inside(line: RawLine, img: PageImage) -> bool:
    cx, cy = (line.x0 + line.x1) / 2, (line.y0 + line.y1) / 2
    return img.x0 <= cx <= img.x1 and img.y0 <= cy <= img.y1


def close_gaps(
    lines: list[RawLine], images: list[PageImage]
) -> tuple[list[RawLine], list[tuple[PageImage, float]]]:
    """Lines with the text below each picture moved up into its place.

    The first line below a picture moves to one line spacing below the
    line above it, as if the picture weren't there: the space a layout
    leaves around a picture says nothing about scene breaks. A picture with
    text beside it (wrapped around) leaves no hole, so nothing moves.
    Returns the lines and each picture with its new position (just below
    the line above it).
    """
    gaps = [
        b.y0 - a.y0 for a, b in zip(lines, lines[1:]) if a.page == b.page and b.y0 > a.y0
    ]
    spacing = median(gaps) if gaps else 14.0
    by_page: dict[int, list[PageImage]] = defaultdict(list)
    for img in images:
        by_page[img.page].append(img)
    out = list(lines)
    spots: list[tuple[PageImage, float]] = []
    for page, pics in by_page.items():
        idx = [i for i, ln in enumerate(lines) if ln.page == page]
        spot: float | None = None
        # `lines` has the original positions, `out` the moved ones.
        for img in sorted(pics, key=lambda im: im.y0):
            above = [i for i in idx if lines[i].y1 <= img.y0 + 1]
            below = [i for i in idx if lines[i].y0 >= img.y1 - 1]
            beside = any(lines[i].y0 < img.y1 - 1 and lines[i].y1 > img.y0 + 1 for i in idx)
            if above and (spot is None or out[above[-1]].y0 > spot):
                anchor = out[above[-1]].y0
            else:  # page top, or right below the previous picture
                anchor = spot if spot is not None else img.y0
            if below and not beside:
                target = anchor + spacing
                shift = out[below[0]].y0 - target
                for i in below:
                    out[i] = replace(out[i], y0=out[i].y0 - shift, y1=out[i].y1 - shift)
            spot = anchor + 0.01
            spots.append((img, spot))
    spots.sort(key=lambda s: (s[0].page, s[1]))
    return out, spots


def place(
    paragraphs: list[Paragraph],
    spots: list[tuple[PageImage, float]],
    text_width: float,
) -> tuple[list[Paragraph], list[PageImage]]:
    """Paragraphs with IMAGE paragraphs inserted, and the pictures to store.

    Each picture goes before the first paragraph that starts below it.
    A picture placed twice is stored once; its shown width (a share of the
    text width) is taken from its first placement.
    """
    out: list[Paragraph] = []
    files: dict[str, PageImage] = {}
    pending = list(spots)

    def flush(page: int, y0: float) -> None:
        while pending and (pending[0][0].page, pending[0][1]) < (page, y0):
            img, y = pending.pop(0)
            if img.name not in files:
                scale = img.width / text_width if text_width > 0 else 1.0
                files[img.name] = replace(img, scale=1.0 if scale > FULL_WIDTH else round(scale, 2))
            out.append(Paragraph(text=img.name, page=img.page, kind=ParagraphKind.IMAGE, y0=y))

    for p in paragraphs:
        flush(p.page, p.y0)
        out.append(p)
    flush(10**9, 0.0)
    return out, list(files.values())
