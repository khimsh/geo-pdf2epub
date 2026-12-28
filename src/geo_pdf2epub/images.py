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
   A picture with text beside it (wrapped around, or a decorated initial
   letter) is floated to its side at the start of that text's paragraph.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from statistics import median

from .messages import note
from .models import Note, NoteKind, PageImage, Paragraph, ParagraphKind, RawLine, image_ref

# Pictures smaller than this (points, either side) are ornaments or lettering.
MIN_SIZE = 40.0
# The same picture on this many pages is page decoration.
MAX_REPEATS = 3
# Lines that end this close together (points) end at one edge.
EVEN = 3.0
# This many text lines inside a picture's box: it's a background.
BACKGROUND_LINES = 2
# A title is at least this much larger than the text (points); two lines of one
# title are at most twice its size apart (paragraphs.py).
HEADING_SIZE = 1.5
# Line spacings left for a picture that stands for text (loose.py); less than
# a scene break.
NEEDED_ROOM = 1.4
# Shown at full text width when wider than this share of it.
FULL_WIDTH = 0.9
# Wider than this share of the text width, a picture isn't floated beside
# text in the EPUB (too little room left): it's shown on its own.
MAX_FLOAT = 0.6
# Narrower than this share and beside a paragraph's first lines: maybe a
# decorated initial letter, whose letter is in the picture, not the text.
INITIAL_WIDTH = 0.25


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
        if img.needed:
            kept.append(img)
        elif min(img.width, img.height) < MIN_SIZE:
            small[img.page] += 1
        elif len(pages[img.key]) >= MAX_REPEATS:
            if img.key not in repeated:
                repeated.add(img.key)
                notes.append(_note(img, "image.repeated", n=len(pages[img.key])))
        elif sum(_inside(ln, img) for ln in by_page[img.page]) >= BACKGROUND_LINES:
            notes.append(_note(img, "image.background"))
        else:
            kept.append(img)
    for page, count in sorted(small.items()):
        notes.append(
            note(page, NoteKind.IMAGE, "image.small", count=count, size=f"{MIN_SIZE:.0f}")
        )
    return kept, notes


def _note(img: PageImage, key: str, **params: int | str) -> Note:
    size = f"{img.width:.0f}×{img.height:.0f}pt"
    return note(img.page, NoteKind.IMAGE, key, f"{img.name} {size}", **params)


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
    text beside it (wrapped around) leaves no hole, unless it reaches down
    past that text; the lines beside it then count as full ones (_widen).
    Returns the lines and each picture with its new position (just below
    the line above it).
    """
    gaps = [
        b.y0 - a.y0 for a, b in zip(lines, lines[1:]) if a.page == b.page and b.y0 > a.y0
    ]
    spacing = median(gaps) if gaps else 14.0
    body = median(ln.font_size for ln in lines) if lines else 0.0
    by_page: dict[int, list[PageImage]] = defaultdict(list)
    for img in images:
        by_page[img.page].append(img)
    out = list(lines)
    edges = {  # the text's right edge, on even and odd pages
        odd: ends[len(ends) * 9 // 10]
        for odd in (0, 1) if (ends := sorted(ln.x1 for ln in lines if ln.page % 2 == odd))
    }
    spots: list[tuple[PageImage, float]] = []
    for page, pics in by_page.items():
        idx = [i for i, ln in enumerate(lines) if ln.page == page]
        spot: float | None = None
        column: list[tuple[PageImage, list[int]]] = []  # pictures on the right, the lines beside
        # `lines` has the original positions, `out` the moved ones.
        for img in sorted(pics, key=lambda im: im.y0):
            above = [i for i in idx if lines[i].y1 <= img.y0 + 1]
            below = [i for i in idx if lines[i].y0 >= img.y1 - 1]
            beside = [i for i in idx if lines[i].y0 < img.y1 - 1 and lines[i].y1 > img.y0 + 1]
            if beside:
                # Text runs beside it: float it to its side, by the first such line.
                text_mid = median((lines[i].x0 + lines[i].x1) / 2 for i in beside)
                side = "left" if (img.x0 + img.x1) / 2 < text_mid else "right"
                # Its position where that line now is (pictures above move text up).
                spots.append((replace(img, side=side), out[beside[0]].y0))
                if side == "right":
                    column.append((img, beside))
                # It may reach further down than the text beside it.
                if below and below[0] == beside[-1] + 1:
                    hole = out[below[0]].y0 - out[beside[-1]].y0 - spacing
                    if hole > 0 and img.y1 - lines[beside[-1]].y1 > 0.5 * hole:
                        for i in below:
                            out[i] = replace(out[i], y0=out[i].y0 - hole, y1=out[i].y1 - hole)
                continue
            if above and (spot is None or out[above[-1]].y0 > spot):
                anchor = out[above[-1]].y0
            else:  # page top, or right below the previous picture
                anchor = spot if spot is not None else img.y0
            if below:
                # One that stands for text keeps some room: what is above and
                # below it doesn't belong together.
                room = spacing
                if img.needed:
                    size = lines[below[0]].font_size
                    room = 2.1 * size if size >= body + HEADING_SIZE else NEEDED_ROOM * spacing
                target = anchor + room
                shift = out[below[0]].y0 - target
                for i in below:
                    out[i] = replace(out[i], y0=out[i].y0 - shift, y1=out[i].y1 - shift)
            spot = anchor + 0.01
            spots.append((img, spot))
        if column:  # pictures one under another have one column of text beside them
            _widen(
                out, sorted({i for _, on in column for i in on}), min(im.x0 for im, _ in column),
                edges[page % 2],
            )
    spots.sort(key=lambda s: (s[0].page, s[1]))
    return out, spots


def _widen(lines: list[RawLine], beside: list[int], left: float, right: float) -> None:
    """Move the ends of the lines that wrap around pictures (from `left` on) as
    far as the text's own edge is from theirs, so that a full line there isn't
    read as a short one."""
    wrapped = [i for i in beside if lines[i].x1 <= left + 1]
    edge = max((lines[i].x1 for i in wrapped), default=0.0)
    if sum(lines[i].x1 > edge - EVEN for i in wrapped) < 2 or edge > right - EVEN:
        return  # not wrapped: lines that end where they like
    for i in wrapped:
        lines[i] = replace(lines[i], x1=lines[i].x1 + right - edge)


def place(
    paragraphs: list[Paragraph],
    spots: list[tuple[PageImage, float]],
    text_width: float,
) -> tuple[list[Paragraph], list[PageImage], list[Note]]:
    """Paragraphs with the pictures put in, the pictures to store, and notes.

    Each picture goes before the first paragraph that starts below it. One
    with text beside it goes into the paragraph holding the first line
    beside it, at its start, as an `image_ref` floated to its side (unless
    it's too wide to float). A picture placed twice is stored once; its
    shown width (a share of the text width) is from its first placement.
    """
    files: dict[str, PageImage] = {}

    def stored(img: PageImage) -> PageImage:
        if img.name not in files:
            scale = img.width / text_width if text_width > 0 else 1.0
            files[img.name] = replace(img, scale=1.0 if scale > FULL_WIDTH else round(scale, 2))
        return files[img.name]

    blocks: list[tuple[PageImage, float]] = []
    floats: list[tuple[PageImage, float]] = []
    for img, y in spots:
        too_wide = text_width > 0 and img.width / text_width > MAX_FLOAT
        (floats if img.side and not too_wide else blocks).append((img, y))

    out: list[Paragraph] = []
    pending = list(blocks)

    def flush(page: int, y0: float) -> None:
        while pending and (pending[0][0].page, pending[0][1]) < (page, y0):
            img, y = pending.pop(0)
            stored(img)
            out.append(Paragraph(text=img.name, page=img.page, kind=ParagraphKind.IMAGE, y0=y))

    for p in paragraphs:
        flush(p.page, p.y0)
        out.append(p)
    flush(10**9, 0.0)

    notes: list[Note] = []
    for img, y in floats:
        # The paragraph holding the first line beside the picture.
        host = None
        for p in out:
            if p.kind not in (ParagraphKind.IMAGE, ParagraphKind.SCENE_BREAK) and (p.page, p.y0) <= (img.page, y + 0.5):
                host = p
        if host is None:
            continue
        host.text = image_ref(stored(img).key) + host.text
        initial = (  # small, and the paragraph opens beside it
            text_width > 0
            and img.width / text_width < INITIAL_WIDTH
            and host.page == img.page
            and abs(host.y0 - y) < 1
        )
        notes.append(_note(img, "image.initial" if initial else "image.floated", side=img.side))
    return out, list(files.values()), notes
