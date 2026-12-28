"""What a page's drawing is made of: frames, tables and pictures.

A PDF draws a box, a table's lines and an illustration with the same few
commands, thousands of small ones on a page. They are told apart by size,
by what text they hold, and by how they meet.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace

from .models import Box, Grid, PageShapes, RawLine, plain

# A frame is at least this large (points), holds at least this many lines, and
# isn't the page's own background (share of the page).
FRAME_WIDTH, FRAME_HEIGHT = 90.0, 30.0
FRAME_LINES = 2
FRAME_MAX = 0.75
# Frames this alike are one: a panel, its outline and its shadow.
SAME_FRAME = 0.8
# A drawing thinner than this is a line; a table has lines at least this long.
THIN = 2.0
RULE = 12.0
# Lines this close are at the same place.
SNAP = 3.0
MIN_ROWS = MIN_COLUMNS = 2
# Squared paper: cells too small to write in.
MIN_CELL = 16.0
# A panel, not a cell, covers more of the page than this.
CELL_MAX = 0.08
# Drawn pieces this close belong to one picture; this many make one.
NEAR = 4.0
MIN_PIECES = 6
# A picture is at least this large both ways.
MIN_PICTURE = 28.0
# The words beside a part of a picture, at most; a numbered item isn't one.
LABEL_WORDS = 4
TINY = 8.0  # type this small (points) is on maps: "მ. უშბა" is no item there
_ITEM = re.compile(r"\W*(?:\d{1,3}|[ა-ჰa-z])[.)]\s*")
# Pictures repeated on this many pages are decoration; small ones wherever they are.
DECORATION = 3
ICON = 85.0
# A picture covering this much of the page is more than a title's background.
MAP = 0.2
# A title's background is at most this many times as tall as the title.
PLATE = 4
# With more words than this printed on it, it's a background.
MAX_WORDS = 14


def area(box: Box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def overlap(a: Box, b: Box) -> Box:
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def union(a: Box, b: Box) -> Box:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def inside(a: Box, b: Box) -> float:
    """How much of `a` lies in `b`."""
    x, y = max(a[2] - a[0], 0.1), max(a[3] - a[1], 0.1)  # lines have no area
    o = overlap(a, b)
    if o[2] < o[0] or o[3] < o[1]:
        return 0.0
    return max(o[2] - o[0], 0.1) * max(o[3] - o[1], 0.1) / (x * y)


def box_of(line: RawLine) -> Box:
    return line.x0, line.y0, line.x1, line.y1


def words_on(box: Box, lines: Sequence[RawLine]) -> float:
    """Words of running text on the box; labels don't count."""
    return sum(len(plain(ln.text).split()) * inside(box_of(ln), box) for ln in lines if not is_label(ln))


def frames(
    drawn: Sequence[Box], lines: Sequence[RawLine], page: Box, title_size: float
) -> list[Box]:
    """Boxes and panels with text in them, the larger first. A label in larger
    type may sit on a box's edge; nothing else may."""
    found: list[Box] = []
    texts = [box_of(ln) for ln in lines if ln.font_size < title_size]
    for box in sorted(set(drawn), key=area):
        if box[2] - box[0] < FRAME_WIDTH or box[3] - box[1] < FRAME_HEIGHT:
            continue
        if area(box) > FRAME_MAX * area(page) or box[2] - box[0] > 0.95 * (page[2] - page[0]):
            continue
        if sum(inside(t, box) > 0.9 for t in texts) < FRAME_LINES:
            continue
        if any(0.2 < inside(t, box) < 0.8 for t in texts):
            continue  # its edge runs through text: part of the page's decoration
        # A shadow or an outline around a frame already found; a panel cut in
        # two by the page's drawing overlaps others without holding them.
        if any(area(overlap(box, f)) > SAME_FRAME * max(area(box), area(f)) for f in found):
            continue
        held = [f for f in found if inside(f, box) > 0.95]
        if len([t for t in texts if inside(t, box) > 0.9 and not any(inside(t, f) > 0.9 for f in held)]) == 0:
            continue  # nothing of its own but the frames in it
        if any(0 < inside(f, box) < 0.95 and inside(box, f) < 0.95 and area(overlap(f, box)) > 0 for f in found):
            continue
        found.append(box)
    return found[::-1]


def _places(values: Sequence[float]) -> list[float]:
    """Values closer than SNAP made one."""
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= SNAP:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def _drawn_between(rules: list[Box], at: float, lo: float, hi: float, along: int) -> bool:
    """Whether a line covers most of lo..hi at `at`; along: 0 across, 1 down."""
    return any(
        abs(r[1 - along] - at) <= SNAP and min(hi, r[along + 2]) - max(lo, r[along]) >= 0.6 * (hi - lo)
        for r in rules
    )


def _trimmed(
    ys: list[float], xs: list[float], hs: list[Box], vs: list[Box]
) -> tuple[list[float], list[float]]:
    """A table's lines without the rows and columns that aren't divided: a
    panel it stands on, or a line that runs on to another drawing. Of what
    is left, the longest stretch."""
    def stretch(bands: list[float], at: list[float], rules: list[Box], along: int) -> list[float]:
        runs: list[list[float]] = [[]]
        for lo, hi in zip(bands, bands[1:]):
            if any(_drawn_between(rules, v, lo, hi, along) for v in at[1:-1]):
                runs[-1] = runs[-1] or [lo]
                runs[-1].append(hi)
            else:
                runs.append([])
        return max(runs, key=len)

    for _ in range(3):  # fewer rows can leave columns undivided, and back
        ys = stretch(ys, xs, vs, 1)
        xs = stretch(xs, ys, hs, 0)
    return ys, xs


def grids(drawn: Sequence[Box], text_in: Callable[[Box], str | None], page: Box) -> list[Grid]:
    """Tables drawn with lines or as cells side by side.

    `text_in` gives the text in a cell, None if it can't be told.
    """
    across: list[Box] = []  # horizontal lines
    down: list[Box] = []
    for x0, y0, x1, y1 in {(round(a, 1), round(b, 1), round(c, 1), round(d, 1)) for a, b, c, d in drawn}:
        w, h = x1 - x0, y1 - y0
        if w > 0.9 * (page[2] - page[0]) or h > 0.9 * (page[3] - page[1]):
            continue
        if h <= THIN and w >= RULE:
            across.append((x0, y0, x1, y1))
        elif w <= THIN and h >= RULE:
            down.append((x0, y0, x1, y1))
        elif w >= MIN_CELL and h >= RULE and w * h < CELL_MAX * area(page):  # a cell's outline
            across += [(x0, y0, x1, y0), (x0, y1, x1, y1)]
            down += [(x0, y0, x0, y1), (x1, y0, x1, y1)]
    if len(across) < MIN_ROWS + 1 or len(down) < MIN_COLUMNS + 1 or len(across) * len(down) > 250_000:
        return []

    # Lines that meet are one table.
    parent = list(range(len(across) + len(down)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(across):
        for j, d in enumerate(down):
            if a[0] - SNAP <= d[0] <= a[2] + SNAP and d[1] - SNAP <= a[1] <= d[3] + SNAP:
                parent[root(i)] = root(len(across) + j)
    groups: dict[int, tuple[list[Box], list[Box]]] = {}
    for i, a in enumerate(across):
        groups.setdefault(root(i), ([], []))[0].append(a)
    for j, d in enumerate(down):
        groups.setdefault(root(len(across) + j), ([], []))[1].append(d)

    out: list[Grid] = []
    for hs, vs in groups.values():
        ys, xs = _places([h[1] for h in hs]), _places([v[0] for v in vs])
        ys, xs = _trimmed(ys, xs, hs, vs)
        if len(ys) <= MIN_ROWS or len(xs) <= MIN_COLUMNS:
            continue
        box = (xs[0], ys[0], xs[-1], ys[-1])
        if min(b - a for v in (xs, ys) for a, b in zip(v, v[1:])) < MIN_CELL / 1.5:
            continue  # squared paper, or boxes one in another

        sides = [
            _drawn_between(vs, x, y0, y1, 1) for x in xs[1:-1] for y0, y1 in zip(ys, ys[1:])
        ] + [_drawn_between(hs, y, x0, x1, 0) for y in ys[1:-1] for x0, x1 in zip(xs, xs[1:])]
        if sum(sides) < 0.6 * len(sides):
            continue  # boxes that touch, not a table
        rows: list[tuple[str, ...]] | None = []
        if not all(sides) and (len(sides) < 7 or area(box) > 0.5 * area(page)):
            continue  # panels that touch
        if all(sides):
            for y0, y1 in zip(ys, ys[1:]):
                cells = [text_in((x0, y0, x1, y1)) for x0, x1 in zip(xs, xs[1:])]
                if any(c is None for c in cells) or rows is None:
                    rows = None
                    break
                rows.append(tuple(c or "" for c in cells))
        else:
            rows = None
        out.append(Grid(box, tuple(rows) if rows is not None else None))
    # A table inside another is its cells' decoration.
    out.sort(key=lambda g: -area(g.box))
    return [g for i, g in enumerate(out) if not any(inside(g.box, o.box) > 0.9 for o in out[:i])]


def pictures(
    placed: Sequence[Box], drawn: Sequence[Box], lines: Sequence[RawLine], page: Box,
    taken: Sequence[Box], framed: Sequence[Box], title_size: float,
) -> list[Box]:
    """Photographs (`placed`) and drawings (from the pieces `drawn`), those
    that touch as one. Panels, banners and tables (`taken`) aren't pictures, nor are
    the outlines of frames (`framed`)."""
    limit = 0.6 * area(page)
    pieces = [b for b in drawn if area(b) < 0.25 * area(page) and not any(inside(b, t) > 0.95 for t in taken)]
    # A panel behind text, a line, and a table's or a chart's empty frame.
    titles = [box_of(ln) for ln in lines if ln.font_size >= title_size]
    pieces = [
        b for b in pieces
        if words_on(b, lines) <= 3
        and not any(inside(t, b) > 0.5 for t in titles)  # a title's plate
        and not any(area(overlap(b, f)) > SAME_FRAME * max(area(b), area(f)) for f in framed)
    ]
    placed = [
        b for b in placed
        if not _is_plate(b, [ln for ln in lines if inside(box_of(ln), b) > 0.5], title_size, page)
    ]
    groups = _touching([(b, 1) for b in pieces] + [(b, MIN_PIECES) for b in placed if area(b) < limit])
    out: list[Box] = []
    for box, count in groups:
        if min(box[2] - box[0], box[3] - box[1]) < MIN_PICTURE or count < MIN_PIECES:
            continue
        if max(box[2] - box[0], box[3] - box[1]) < ICON and any(area(overlap(t, box)) > 0 for t in titles):
            continue  # an icon at a heading, with a piece of its plate
        if box[3] - box[1] < ICON and _covers_text(box, lines) and any(
            0.05 < inside(box, f) < 0.95 for f in framed
        ):
            continue  # a label sitting on a frame's edge
        on = [ln for ln in lines if inside(box_of(ln), box) > 0.5]
        if words_on(box, lines) > MAX_WORDS or _is_plate(box, on, title_size, page):
            # Printed over: a background. Photographs on it are still pictures.
            out += [
                b for b, _ in _touching([(p, 1) for p in placed if inside(p, box) > 0.9 and area(p) < limit])
                if min(b[2] - b[0], b[3] - b[1]) >= MIN_PICTURE and words_on(b, lines) <= MAX_WORDS
                and not _is_plate(b, [ln for ln in lines if inside(box_of(ln), b) > 0.5], title_size, page)
            ]
            continue
        plates = [ln.y1 for ln in on if ln.font_size >= title_size and ln.y1 < box[1] + 0.35 * (box[3] - box[1])]
        if plates and max(ln.width for ln in on if ln.y1 in plates) > 0.25 * (box[2] - box[0]):
            box = (box[0], max(plates), box[2], box[3])  # a chapter's photograph under its title
        for f in framed:
            # A backdrop running on behind a box of text ends where the box starts.
            if box[1] < f[1] - MIN_PICTURE and f[1] < box[3] < f[3] and _covers_text(overlap(box, f), lines):
                box = (box[0], box[1], box[2], f[1])
        out.append(box)
    kept: list[Box] = []
    for box in sorted(set(out), key=lambda b: -area(b)):
        if not any(inside(box, k) > 0.7 for k in kept):
            kept.append(box)
    return kept


def _covers_text(box: Box, lines: Sequence[RawLine]) -> bool:
    return any(_worded(ln) and area(overlap(box_of(ln), box)) > 0 for ln in lines)


def _is_plate(box: Box, on: Sequence[RawLine], title_size: float, page: Box) -> bool:
    """A title's background, not much taller than the title. (A map may have
    a sea's name in large type, a graph the word "sample".)"""
    return area(box) < MAP * area(page) and any(
        ln.font_size >= title_size and PLATE * ln.height > box[3] - box[1] for ln in on
    )


def is_label(line: RawLine) -> bool:
    """A few words, as printed beside the parts of a picture; not "1. ..."."""
    text = plain(line.text).strip()
    words = sum(len(w) > 1 for w in text.split())  # "კ ო დ ო რ ი" is one word
    return words <= LABEL_WORDS and (line.font_size < TINY or _ITEM.match(text) is None)


def with_labels(box: Box, lines: Sequence[RawLine]) -> Box:
    """A picture's box, stretched over the labels that reach into it, unless
    that takes in the text beside it."""
    wide = box
    for ln in lines:
        text = box_of(ln)
        if is_label(ln) and 0 < inside(text, box) < 1 and area(overlap(text, box)) > 0:
            wide = union(wide, text)
    return wide if words_on(wide, lines) <= words_on(box, lines) + 1 else box


def _worded(line: RawLine) -> bool:
    return sum(c.isalpha() for c in plain(line.text)) >= 3


def _touching(items: list[tuple[Box, int]]) -> list[tuple[Box, int]]:
    """Boxes closer than NEAR joined, and how many each is made of."""
    items = sorted(items, key=lambda i: i[0][1])
    out: list[tuple[Box, int]] = []
    for box, n in items:
        merged = True
        while merged:
            merged = False
            for k, (other, m) in enumerate(out):
                if (
                    box[0] - NEAR <= other[2] and other[0] - NEAR <= box[2]
                    and box[1] - NEAR <= other[3] and other[1] - NEAR <= box[3]
                ):
                    box, n = union(box, other), n + m
                    del out[k]
                    merged = True
                    break
        out.append((box, n))
    return out


def without_decoration(pages: dict[int, PageShapes]) -> dict[int, PageShapes]:
    """The shapes without pictures that repeat: at one spot, or an icon of one
    size anywhere, on DECORATION pages or more."""
    def spot(b: Box) -> tuple[int, ...]:
        return tuple(round(v / SNAP) for v in b)

    def icon(b: Box) -> tuple[int, int] | None:
        w, h = b[2] - b[0], b[3] - b[1]
        return (round(w), round(h)) if max(w, h) < ICON else None

    spots: Counter[object] = Counter()
    for s in pages.values():
        spots.update({spot(b) for b in s.pictures} | {icon(b) for b in s.pictures})

    def real(b: Box) -> bool:
        return spots[spot(b)] < DECORATION and (icon(b) is None or spots[icon(b)] < DECORATION)

    return {p: replace(s, pictures=tuple(filter(real, s.pictures))) for p, s in pages.items()}
