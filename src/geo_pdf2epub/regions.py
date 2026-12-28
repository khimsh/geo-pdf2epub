"""Pages laid out in columns, boxes and pictures, as in school textbooks.

The rest of the program reads a page as one column of text with one pair of
margins. A textbook page is several texts side by side: the lesson, a note
in the margin, exercises in a frame, captions. Read as one column their
lines mix, and every line of a narrow one looks like a paragraph's end.

So such a page is cut into regions first. A page is divided at its widest
empty strip, across or down, and the parts again, until none is left; a
frame counts as one piece from outside and is divided on its own. Each
region then has margins of its own to tell its paragraphs by.

The main column is read before what stands beside it, so a chapter's text
goes on from page to page with the notes after it.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from itertools import count
from statistics import median

from .clean import LARGER_NUMBER, body_font_size
from .hyphens import HYPHENS, Dehyphenator
from .images import FULL_WIDTH
from .messages import note
from .models import (
    BOLD_OFF,
    BOLD_ON,
    Box,
    Grid,
    Note,
    NoteKind,
    PageImage,
    PageShapes,
    Paragraph,
    ParagraphKind,
    RawLine,
    is_scene_mark,
    plain,
)
from .shapes import LABEL_WORDS, area, box_of, inside, is_label, overlap, union

# A book is read by regions when this share of its pages have columns or frames.
# Textbooks with pictures have it on 0.6 to 1.0 of them, other books on up to 0.1.
MIN_SHARE = 0.3
# Text side by side: this many lines in each column.
COLUMN_LINES = 4
# An empty strip this wide (points) divides columns, this high (in lines of
# text) blocks.
GUTTER = 9.0
BLOCK_GAP = 0.9
# The narrower of two columns is a note beside the other below this share.
NARROW = 0.75
# A line of a main column is at least this long (points).
MAIN_WIDTH = 180.0
# A paragraph's first line is set in this far (points).
INDENT = 5.0
# Space between lines this many times the usual one starts a paragraph.
WIDE_GAP = 1.3
UNFINISHED_GAP = 1.8
# Verse: this many short lines in a row, few of them ending a sentence.
MIN_VERSE = 4
_ITEM = re.compile(r"(?:\d{1,3}\s*[.)*]|[ა-ჰa-zA-Z]\s*(?:\)|\.(?:\s|$))|[•●■▪◆★]|[–—-]\s+[^\W\d])")
# An item's number printed in a badge, without a full stop: in bold by itself.
_BADGE = re.compile(f"{BOLD_ON}\\d{{1,2}}\\s*{BOLD_OFF}\\s*[^\\W\\d_]")
_DIALOGUE = re.compile(r"[–—]\s*\S")
_ENDS = re.compile(r"[.!?…:;»“”\")]\W*$")
_GEORGIAN = re.compile(r"[ა-ჰ]{2,}")


@dataclass(slots=True)
class _Piece:
    """Something with a place on the page: a line, a picture, a table, a frame."""

    box: Box
    line: int = -1  # index of the text line
    picture: bool = False
    grid: Grid | None = None
    frame: list[_Piece] | None = None


@dataclass(slots=True)
class Region:
    """A block of text lines, or one picture, table or frame."""

    page: int
    box: Box
    lines: list[int] = field(default_factory=list)
    picture: bool = False
    grid: Grid | None = None
    frame: int = 0  # number of the frame it's in
    main: bool = True  # in the page's main column
    caption: bool = False  # the text of the picture beside it


def side_by_side(lines: list[RawLine]) -> bool:
    """Whether a page has two columns of text."""
    boxes = [box_of(ln) for ln in lines if ln.x1 - ln.x0 > 40]
    if len(boxes) < 2 * COLUMN_LINES:
        return False
    for x in sorted({b[0] for b in boxes}):
        left = [b for b in boxes if b[2] <= x - GUTTER / 3]
        right = [b for b in boxes if b[0] >= x - 1]
        if len(left) < COLUMN_LINES or len(right) < COLUMN_LINES:
            continue
        top = max(min(b[1] for b in left), min(b[1] for b in right))
        bottom = min(max(b[3] for b in left), max(b[3] for b in right))
        level = [sum(top - 2 <= b[1] and b[3] <= bottom + 2 for b in side) for side in (left, right)]
        across = sum(b[0] < x - 1 and b[2] > x - GUTTER / 3 and top < b[1] < bottom for b in boxes)
        if min(level) >= COLUMN_LINES and across <= 1:
            return True
    return False


def laid_out(lines: list[RawLine], shapes: Mapping[int, PageShapes]) -> bool:
    """Whether the book's pages are laid out in regions, judging by `shapes`
    of some or all of its pages."""
    by_page: defaultdict[int, list[RawLine]] = defaultdict(list)
    for line in lines:
        by_page[line.page].append(line)
    pages = [p for p in shapes if by_page[p]]
    found = sum(bool(shapes[p].frames) or side_by_side(by_page[p]) for p in pages)
    return bool(pages) and found >= MIN_SHARE * len(pages)


def divide(lines: list[RawLine], shapes: Mapping[int, PageShapes], titles: Collection[int]) -> list[Region]:
    """Every page's regions in reading order. `titles` are chapter titles'
    lines: each is a region of its own, above whatever is level with it."""
    by_page: defaultdict[int, list[int]] = defaultdict(list)
    for i, line in enumerate(lines):
        by_page[line.page].append(i)
    body = body_font_size(lines)
    out: list[Region] = []
    numbers = count(1)
    for page in sorted({*by_page, *shapes}):
        shape = shapes.get(page) or PageShapes(0, 0)
        pieces = _pieces(by_page[page], lines, shape, set(titles))
        found: list[Region] = []
        step = body * BLOCK_GAP
        for part in _by_titles(pieces, set(titles)):
            found += _regions(page, part, step, numbers)
        out += _with_captions(found, lines, body)
    return out


def _pieces(
    idxs: list[int], lines: list[RawLine], shape: PageShapes, titles: set[int]
) -> list[_Piece]:
    """What is on a page, frames holding what's in them."""
    pictures = [_Piece(b, picture=True) for b in shape.pictures]
    pictures += [_Piece(g.box, grid=g) for g in shape.grids]
    texts = [
        _Piece(box_of(lines[i]), line=i)
        for i in idxs
        if i in titles or not any(inside(box_of(lines[i]), p.box) > 0.5 for p in pictures)
    ]
    # A caption or a label printed upright on a drawing stays with it; other
    # text turned on its side is a tab or an axis, no part of the text.
    texts = [t for t in texts if t.line in titles or not _turned(lines[t.line])]
    loose = pictures + texts
    # The smallest frames first, so each takes what isn't in a frame within it.
    for box in reversed(shape.frames):
        held = [p for p in loose if inside(p.box, box) > (0.5 if p.line >= 0 else 0.8) and p.line not in titles]
        if not held:
            continue
        rest = [p for p in loose if not any(p is h for h in held)]
        if _labelled_picture(held, lines):
            loose = [*rest, _Piece(box, picture=True)]
        elif sum(p.line >= 0 for p in held) >= 2 or any(p.frame for p in held):
            loose = [*rest, _Piece(box, frame=held)]
    return loose


def _turned(line: RawLine) -> bool:
    return line.height > 2.5 * line.font_size and line.width < line.height and len(plain(line.text).strip()) > 2


def _labelled_picture(held: list[_Piece], lines: list[RawLine]) -> bool:
    """A frame holding a drawing and words on its parts: all one picture."""
    texts = [lines[p.line] for p in held if p.line >= 0]
    drawn = sum(area(p.box) for p in held if p.picture)
    return drawn > 0 and all(is_label(ln) and ln.width < 120 for ln in texts) and not any(p.frame or p.grid for p in held)


def _by_titles(pieces: list[_Piece], titles: set[int]) -> list[list[_Piece]]:
    """A page's pieces cut at its chapter titles: a title starts what follows,
    whatever is beside it."""
    marks = sorted((p for p in pieces if p.line in titles), key=lambda p: p.box[1])
    out: list[list[_Piece]] = []
    rest = [p for p in pieces if p.line not in titles]
    for mark in marks:
        above = [p for p in rest if p.box[3] <= mark.box[1] + 2]
        out += [above, [mark]]
        rest = [p for p in rest if p.box[3] > mark.box[1] + 2]
    return [part for part in [*out, rest] if part]


def _regions(page: int, pieces: list[_Piece], step: float, numbers: Iterator[int]) -> list[Region]:
    """The regions of a page or a frame; `numbers` numbers the frames."""
    out: list[Region] = []
    for group, main in _cut(pieces, step, True):
        texts = sorted((p for p in group if p.line >= 0), key=lambda p: (p.box[1], p.box[0]))
        # Pictures and frames that text runs around: it's cut at their tops.
        for piece in sorted((p for p in group if p.line < 0), key=lambda p: (p.box[1], p.box[0])):
            above = [p for p in texts if (p.box[1] + p.box[3]) / 2 < piece.box[1]]
            if above:
                out.append(_text_region(page, above, main))
                texts = [p for p in texts if not any(p is a for a in above)]
            if piece.frame is not None:
                number = next(numbers)
                for r in _regions(page, piece.frame, step, numbers):
                    out.append(replace(r, main=False, frame=r.frame or number))
            else:
                out.append(Region(page, piece.box, picture=piece.picture, grid=piece.grid, main=main))
        if texts:
            out.append(_text_region(page, texts, main))
    return out


def _text_region(page: int, texts: list[_Piece], main: bool) -> Region:
    box = texts[0].box
    for p in texts[1:]:
        box = union(box, p.box)
    return Region(page, box, _rows(texts), main=main)


def _rows(texts: list[_Piece]) -> list[int]:
    """Lines top to bottom; those on one level left to right."""
    rows: list[list[_Piece]] = []
    for p in texts:
        middle = (p.box[1] + p.box[3]) / 2
        if rows and rows[-1][0].box[1] < middle < rows[-1][0].box[3]:
            rows[-1].append(p)
        else:
            rows.append([p])
    return [p.line for row in rows for p in sorted(row, key=lambda p: p.box[0])]


def _cut(pieces: list[_Piece], step: float, main: bool) -> Iterable[tuple[list[_Piece], bool]]:
    """Pieces divided at the widest empty strip, and the parts again."""
    if len(pieces) < 2:
        yield pieces, main
        return
    down = _strips(pieces, 0)
    across = _strips(pieces, 1)
    best: tuple[float, int, float] | None = None
    for axis, strips, least in ((0, down, GUTTER), (1, across, step)):
        for width, at in strips:
            if width >= least and (best is None or width / least > best[0]):
                if axis == 0 and not _columns(pieces, at):
                    continue
                best = (width / least, axis, at)
    if best is None:
        parts = _headed_columns(pieces)
        if len(parts) < 2:
            yield pieces, main
        for part in parts if len(parts) > 1 else []:
            yield from _cut(part, step, main)
        return
    _, axis, at = best
    first = [p for p in pieces if p.box[axis] < at]
    second = [p for p in pieces if p.box[axis] >= at]
    if axis == 1:
        yield from _cut(first, step, main)
        yield from _cut(second, step, main)
        return
    wide = [max(p.box[2] for p in side) - min(p.box[0] for p in side) for side in (first, second)]
    text = [any(p.line >= 0 or p.frame for p in side) for side in (first, second)]
    # Beside a column of running text, not one of a row of small things.
    note_first = wide[0] < NARROW * wide[1] and text[1] and _running(second)
    note_second = wide[1] < NARROW * wide[0] and text[0] and _running(first)
    if note_first:
        yield from _cut(second, step, main)
        yield from _cut(first, step, False)
    else:
        yield from _cut(first, step, main)
        yield from _cut(second, step, main and not note_second)


def _running(pieces: list[_Piece]) -> bool:
    """Whether there is a line of text long enough for a main column."""
    return any(
        p.box[2] - p.box[0] >= MAIN_WIDTH and (p.line >= 0 or p.frame is not None) for p in pieces
    )


def _headed_columns(pieces: list[_Piece]) -> list[list[_Piece]]:
    """Two columns of short lines under or above a line that spans both (a
    poem with its subtitle and author), as [above, columns, below]."""
    for x in sorted({p.box[0] for p in pieces}):
        left = [p for p in pieces if p.box[2] <= x - GUTTER]
        right = [p for p in pieces if p.box[0] >= x - 1]
        across = [p for p in pieces if p.box[0] < x - 1 and p.box[2] > x - GUTTER]
        if min(len(left), len(right)) < COLUMN_LINES or not across:
            continue
        top = min(p.box[1] for p in right)
        bottom = max(p.box[3] for p in right)
        above = [p for p in across if (p.box[1] + p.box[3]) / 2 <= top + 2]
        below = [p for p in across if (p.box[1] + p.box[3]) / 2 >= bottom - 2]
        if len(above) + len(below) < len(across):
            # The column's last line may be the author's, set to the right.
            continue
        level = [p for p in left if top - 2 <= p.box[1] <= bottom]
        if len(level) < COLUMN_LINES:
            continue
        over = [p for p in pieces if p.box[3] <= top + 2 or any(p is a for a in above)]
        under = [p for p in pieces if p.box[1] >= bottom - 2 or any(p is b for b in below)]
        middle = [p for p in pieces if not any(p is q for q in over + under)]
        return [part for part in (over, middle, under) if part]
    return []


def _strips(pieces: list[_Piece], axis: int) -> list[tuple[float, float]]:
    """Empty strips between the pieces along an axis: width, and where it ends."""
    spans = sorted((p.box[axis], p.box[axis + 2]) for p in pieces)
    out: list[tuple[float, float]] = []
    end = spans[0][1]
    for a, b in spans[1:]:
        if a > end:
            out.append((a - end, a))
        end = max(end, b)
    return out


def _columns(pieces: list[_Piece], at: float) -> bool:
    """Whether a strip divides columns, not the numbers or bullets of a list
    from its text."""
    for side in ([p for p in pieces if p.box[0] < at], [p for p in pieces if p.box[0] >= at]):
        if all(p.line >= 0 for p in side) and max(p.box[2] for p in side) - min(p.box[0] for p in side) < 18:
            return False
    return True


def _with_captions(regions: list[Region], lines: list[RawLine], body: float) -> list[Region]:
    """Text in small type right under or beside a picture marked as its caption."""
    for prev, region in zip(regions, regions[1:]):
        if not (region.lines and prev.picture and prev.frame == region.frame):
            continue
        size = median(lines[i].font_size for i in region.lines)
        near = region.box[1] - prev.box[3] < 2 * body and overlap(prev.box, region.box)[2] > overlap(prev.box, region.box)[0]
        if near and size <= body - 0.8 and not _ITEM.match(plain(lines[region.lines[0]].text).strip()):
            region.caption = True
    return regions


@dataclass(slots=True)
class Built:
    paragraphs: list[Paragraph]
    # Pictures to cut from the pages, in the order of the IMAGE paragraphs,
    # whose text is an index into this list until they are.
    pictures: list[tuple[int, Box]]
    notes: list[Note]


def build(lines: list[RawLine], shapes: Mapping[int, PageShapes], titles: Collection[int]) -> Built:
    """The book's paragraphs, region by region."""
    wanted = set(titles)
    regions = divide(lines, shapes, wanted)
    body = body_font_size(lines)
    dehyphenator = Dehyphenator.from_lines(line.text for line in lines)
    out: list[Paragraph] = []
    pictures: list[tuple[int, Box]] = []
    notes: list[Note] = []
    flow: Paragraph | None = None  # the main text's last paragraph, if it may go on
    tables = 0
    for region in regions:
        if region.picture or (region.grid and region.grid.rows is None):
            out.append(_picture(region, len(pictures)))
            pictures.append((region.page, region.box))
            continue
        if region.grid and region.grid.rows is not None:
            tables += 1
            text = "\n".join("\t".join(row) for row in region.grid.rows)
            out.append(Paragraph(text, region.page, ParagraphKind.TABLE, y0=region.box[1], box=region.frame))
            continue
        obstacles = [r.box for r in regions if r.page == region.page and (r.picture or r.grid)]
        made, more = _paragraphs(region, lines, wanted, body, obstacles, dehyphenator)
        notes += more
        if not made:
            continue
        first = made[0]
        before = next((p for p in reversed(out) if p.kind != ParagraphKind.IMAGE), None)
        if before is not None and before.box == region.frame and before.page == region.page and (
            before.kind == ParagraphKind.TEXT
        ):
            flow = before if region.main or region.frame else flow  # only a picture between
        if (region.main or region.frame) and flow is not None and flow.box == region.frame and _goes_on(flow, first):
            flow.text, hyphen = dehyphenator.join(flow.text, first.text, first.page)
            if hyphen:
                notes.append(hyphen)
            made = made[1:]
        out += made
        if region.main and made:
            flow = made[-1] if made[-1].kind == ParagraphKind.TEXT else None
    if summary := dehyphenator.summary():
        notes.append(summary)
    first_page = lines[0].page if lines else 0
    notes.insert(0, note(
        first_page, NoteKind.OTHER, "regions", "",
        pictures=len(pictures), tables=tables, frames=len({r.frame for r in regions if r.frame}),
    ))
    return Built(out, pictures, notes)


def _picture(region: Region, index: int) -> Paragraph:
    return Paragraph(str(index), region.page, ParagraphKind.IMAGE, y0=region.box[1], box=region.frame)


def _goes_on(last: Paragraph, first: Paragraph) -> bool:
    """A sentence broken off at the end of a column or page."""
    end = plain(last.text).rstrip()
    start = plain(first.text).lstrip()
    return (
        first.kind == ParagraphKind.TEXT
        and 0 <= first.page - last.page <= 2
        and abs(first.font_size - last.font_size) < 0.5
        and _ENDS.search(end) is None
        and _ITEM.match(start) is None
        and len(end.split()) > LABEL_WORDS
    )


def _paragraphs(
    region: Region, lines: list[RawLine], titles: set[int], body: float,
    obstacles: list[Box], dehyphenator: Dehyphenator,
) -> tuple[list[Paragraph], list[Note]]:
    """A region's paragraphs, told by its own margins."""
    own = [lines[i] for i in region.lines]
    if not region.caption and not titles & set(region.lines):
        poem, author = _without_author(own)
        if _is_verse(poem):
            made = _stanzas(poem, region.frame)
            for ln in author:
                made.append(Paragraph(
                    ln.text.strip(), ln.page, ParagraphKind.ATTRIBUTION, ln.font_size, ln.y0, region.frame
                ))
            return made, []
    words = [len(plain(ln.text).split()) for ln in own]
    listed = len(own) >= 3 and sum(words) <= 1.5 * len(own) and not any(
        plain(ln.text).strip().endswith(HYPHENS) for ln in own
    )  # a column of single words
    steps = [b.y0 - a.y0 for a, b in zip(own, own[1:]) if b.y0 - a.y0 > 0.5 * b.font_size]
    # The usual line spacing is the least that several lines share.
    step = median(sorted(steps)[: max(1, len(steps) * 2 // 3)]) if steps else 1.3 * body
    region = replace(region, lines=_by_letter(region.lines, lines))
    own = [lines[i] for i in region.lines]
    out: list[list[RawLine]] = []
    kinds: list[ParagraphKind] = []
    prev: RawLine | None = None
    for i, line in zip(region.lines, own):
        text = plain(line.text).strip()
        if is_scene_mark(text):
            prev = None
            continue
        heading = i in titles or (line.font_size >= body + LARGER_NUMBER and _GEORGIAN.search(text) is not None)
        kind = ParagraphKind.HEADING if heading else (
            ParagraphKind.CAPTION if region.caption else ParagraphKind.TEXT
        )
        if prev is not None and kind == kinds[-1] and not (
            listed and line.y0 - prev.y0 > 0.5 * line.font_size
        ) and not _starts(line, prev, out[-1], step, _right(prev, region.box, obstacles), heading):
            out[-1].append(line)
        else:
            out.append([line])
            kinds.append(kind)
        prev = line
    paras: list[Paragraph] = []
    notes: list[Note] = []
    for group, kind in zip(out, kinds):
        text = group[0].text.strip()
        for line in group[1:]:
            text, hyphen = dehyphenator.join(text, line.text.strip(), line.page)
            if hyphen:
                notes.append(hyphen)
        paras.append(Paragraph(text, group[0].page, kind, group[0].font_size, group[0].y0, region.frame))
    return _verse(paras, out), notes


_LETTERED = re.compile(r"\W*([ა-ჰ])\s*[.)]")
_ALPHABET = "აბგდევზთიკლმნოპჟრსტუფქღყშჩცძწჭხჯჰ"


def _by_letter(idxs: list[int], lines: list[RawLine]) -> list[int]:
    """Items set in two columns ("ა  დ", "ბ  ე", "გ  ვ") put in the order of
    their letters."""
    out: list[int] = []
    run: list[tuple[int, int]] = []  # the letter's place in the alphabet, the line
    for i in [*idxs, -1]:
        m = _LETTERED.match(plain(lines[i].text)) if i >= 0 else None
        place = _ALPHABET.index(m[1]) if m else -1
        if m is None or place in [k for k, _ in run]:
            letters = sorted(k for k, _ in run)
            whole = letters == list(range(len(letters)))
            out += [n for _, n in (sorted(run) if whole else run)]
            run = []
        if m is not None:
            run.append((place, i))
        elif i >= 0:
            out.append(i)
    return out


def _is_verse(own: list[RawLine]) -> bool:
    """A block of short lines that stop where a phrase does, as verse does;
    prose stops where its column ends."""
    texts = [plain(ln.text).strip() for ln in own]
    if len(own) < MIN_VERSE or max(ln.x1 for ln in own) - min(ln.x0 for ln in own) < 12 * own[0].font_size:
        return False  # a note this narrow has its lines end anywhere
    if any(_ITEM.match(t) or t.endswith(HYPHENS) for t in texts):
        return False
    if any(b.y0 - a.y0 < 0.5 * b.font_size for a, b in zip(own, own[1:])):
        return False
    words = [len(_GEORGIAN.findall(t)) for t in texts]
    phrases = sum(re.search(r"\W$", t) is not None for t in texts)
    x1s = [ln.x1 for ln in own]
    even = sum(x >= max(x1s) - 2 for x in x1s)  # lines reaching one right edge
    return (
        phrases >= 0.5 * len(own) and even <= 0.4 * len(own)
        and min(words) >= 1 and 2 <= sum(words) / len(words) <= 7
        and sum(re.search(r"[:;]$", t) is not None for t in texts) <= 0.25 * len(own)
    )


def _without_author(own: list[RawLine]) -> tuple[list[RawLine], list[RawLine]]:
    """A poem's lines, and those under it with the author's name: in smaller
    type, or set well to the right."""
    left = median(ln.x0 for ln in own)
    size = median(ln.font_size for ln in own)
    n = len(own)
    while n > max(1, len(own) - 3) and (own[n - 1].font_size < size - 0.5 or own[n - 1].x0 > left + 30):
        n -= 1
    return own[:n], own[n:]


def _stanzas(own: list[RawLine], frame: int) -> list[Paragraph]:
    step = median(b.y0 - a.y0 for a, b in zip(own, own[1:]))
    out: list[Paragraph] = []
    for prev, line in zip([None, *own], own):
        if prev is None or line.y0 - prev.y0 > WIDE_GAP * step:
            out.append(Paragraph(line.text.strip(), line.page, ParagraphKind.POEM, line.font_size, line.y0, frame))
        else:
            out[-1].text += "\n" + line.text.strip()
    return out


def _right(line: RawLine, box: Box, obstacles: list[Box]) -> float:
    """Where a line could have run to: the region's edge, or a picture's."""
    edges = [o[0] for o in obstacles if o[1] < line.y1 and o[3] > line.y0 and o[0] >= line.x1 - 1]
    return min([box[2], *(e - 4 for e in edges)])


def _starts(line: RawLine, prev: RawLine, para: list[RawLine], step: float, right: float, heading: bool) -> bool:
    """Whether `line` starts a paragraph after `prev`."""
    text, before = plain(line.text).strip(), plain(prev.text).strip()
    level = abs(line.y0 - prev.y0) < 0.5 * line.font_size
    if level:
        return line.x0 > prev.x1 + 2 * line.font_size  # side by side: two items
    if heading:
        return abs(line.font_size - prev.font_size) >= 0.5 or line.y0 - prev.y0 > 2 * line.font_size
    if before.endswith(HYPHENS) and len(before) > 1 and before[-2].isalpha():
        return False
    if abs(line.font_size - prev.font_size) >= 1:
        return True
    # Some items are set looser than others: mid-sentence, only a wide gap tells.
    if line.y0 - prev.y0 > (WIDE_GAP if _ENDS.search(before) else UNFINISHED_GAP) * step:
        return True
    if _BADGE.match(line.text.lstrip()):
        return True
    if _ITEM.match(text) and (_ITEM.match(plain(para[0].text).strip()) or line.x0 <= para[0].x0 + INDENT):
        return True
    if _all_bold(line) != _all_bold(prev) and _ENDS.search(before):
        return True
    hanging = _BADGE.match(para[0].text.lstrip()) or _ITEM.match(plain(para[0].text).strip())
    if line.x0 > prev.x0 + INDENT and not (hanging and (prev is para[0] or line.x0 <= para[1].x0 + INDENT)):
        return True  # set in
    if hanging and len(para) > 1 and line.x0 < prev.x0 - INDENT:
        return True  # back out of a list
    return _fits(line, prev, right)


def _all_bold(line: RawLine) -> bool:
    return line.bold and line.text.lstrip().startswith(BOLD_ON)


def _fits(line: RawLine, prev: RawLine, right: float) -> bool:
    """The line's first word had room after `prev`: it was ended on purpose."""
    before, words = plain(prev.text).strip(), plain(line.text).split()
    if not before or not words:
        return True
    letter = prev.width / max(1.0, len(before) - sum(not c.isalnum() for c in before) / 2)
    ended = _ENDS.search(before) is not None
    # Where the sentence goes on, only a good deal of room tells.
    return (len(words[0]) + (1.5 if ended else 4)) * letter <= right - prev.x1


def _verse(paras: list[Paragraph], groups: list[list[RawLine]]) -> list[Paragraph]:
    """Runs of short one-line paragraphs that read as verse joined to a poem."""
    out: list[Paragraph] = []
    run: list[Paragraph] = []

    def close() -> None:
        texts = [plain(p.text) for p in run]
        stopped = sum(re.search(r"[.!?…:;]\W*$", t) is not None for t in texts)
        words = sum(len(_GEORGIAN.findall(t)) for t in texts)
        if len(run) >= MIN_VERSE and stopped <= 0.5 * len(run) and words >= 2 * len(run):
            first = run[0]
            out.append(replace(first, text="\n".join(p.text for p in run), kind=ParagraphKind.POEM))
        else:
            out.extend(run)
        run.clear()

    last: RawLine | None = None
    for p, group in zip(paras, groups):
        line = group[0]
        single = (
            p.kind == ParagraphKind.TEXT
            and len(group) == 1
            and _ITEM.match(plain(p.text).strip()) is None
            and _DIALOGUE.match(plain(p.text).strip()) is None
        )
        if run and (not single or last is None or abs(line.font_size - last.font_size) > 0.5 or abs(line.x0 - last.x0) > 40):
            close()
        if single:
            run.append(p)
        else:
            out.append(p)
        last = line
    close()
    return out


def with_pictures(
    paragraphs: list[Paragraph], cut: list[PageImage], text_width: float
) -> tuple[list[Paragraph], list[PageImage]]:
    """The paragraphs with the pictures cut from the pages in their places.

    A picture that came out blank is left out. Shown as wide, by the text's
    width, as in the book.
    """
    out: list[Paragraph] = []
    used: list[PageImage] = []
    for p in paragraphs:
        if p.kind != ParagraphKind.IMAGE:
            out.append(p)
            continue
        img = cut[int(p.text)] if int(p.text) < len(cut) else None
        if img is None or not img.data:
            continue
        share = img.width / text_width if text_width > 0 else 1.0
        used.append(replace(img, scale=1.0 if share > FULL_WIDTH else round(share, 2)))
        out.append(replace(p, text=img.name))
    return out, used
