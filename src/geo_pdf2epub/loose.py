"""Spots on a page that text can't show: they are kept as printed.

The labels of a small diagram, a row like "○ + □ = 60" or numbers set out in
space come out of a PDF as loose scraps. Where several stand together, or
signs are drawn between the words, that strip of the page becomes a picture.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from statistics import median

from .models import FORMULA, Box, RawLine, plain
from .shapes import area, box_of, inside, overlap, touching, union, words_on

# A scrap has at most this many letters and digits.
SCRAP = 3
# Scraps this close belong together (points across; lines down).
ACROSS, DOWN = 70.0, 1.6
# This many make a spot, or this many signs drawn in a line.
MIN_SCRAPS, MIN_SIGNS = 3, 2
# A word or two in type this much smaller than the text, this close (points),
# is a label.
LABEL_SIZE, LABEL_GAP = 0.85, 3.0
# A shape on more of the page than this is a backdrop or a box.
BACKDROP = 0.1
# A drawing has this many strokes and is this wide (points).
MIN_STROKES, MIN_WIDTH, MIN_HEIGHT = 3, 40.0, 15.0
# A line may run on past the diagram drawn on it by this much.
STICKS_OUT = 40.0
# A drawn sign's size, as shares of the type size.
SIGN_MIN, SIGN_MAX = 0.6, 3.0
# A spot with more whole lines than this in it is text after all.
MAX_LINES = 2
LINE_WORDS = 5
# So has one with more words than this of over three letters.
MAX_WORDS = 16
# "ა. 25;" is text however short.
_LISTED = re.compile(r"\W*(?:\d{1,3}|[ა-ჰa-z])\s*[.)]\s*[^\s.)]")
_WORD = re.compile(r"[^\W\d_]{4,}")
_LEADER = re.compile(r"\.{5}|…{2}")
_ITEM = re.compile(r"\W*(?:\d{1,3}|[ა-ჰa-z])\s*[.)]\W*")


def spots(
    lines: Sequence[RawLine], drawn: Sequence[Box], taken: Sequence[Box], page: Box, title_size: float,
    formulas: Sequence[Box] = (),
) -> list[Box]:
    """The strips of one page to keep as printed; `taken` are its pictures
    and tables already, `formulas` have strokes of their own."""
    lines = [ln for ln in lines if plain(ln.text).strip() and not any(inside(box_of(ln), t) > 0.5 for t in taken)]
    drawn = [b for b in drawn if area(b) < BACKDROP * area(page) and not any(inside(b, t) > 0.5 for t in (*taken, *formulas))]
    # (box, what it is)
    items = [(box_of(ln), "scrap") for ln in lines if _scrap(ln) and not _labels(ln, lines) and not _index(ln, lines)]
    items += [(b, "sign") for b in _signs(lines, drawn)]
    items += [(b, "drawing") for b in _drawings(lines, drawn, page)]
    # A formula alone on its line may be a drawing's label.
    items += [(box_of(ln), "formula") for ln in lines if FORMULA.fullmatch(plain(ln.text).strip())]
    size = max((ln.font_size for ln in lines), default=10.0)
    out: list[Box] = []
    for group in _groups(items, size):
        kinds = Counter(kind for _, kind in group)
        labelled = kinds["drawing"] and kinds["scrap"] + kinds["formula"]
        if kinds["scrap"] < MIN_SCRAPS and kinds["sign"] < MIN_SIGNS and not labelled:
            continue
        box = group[0][0]
        for b, _ in group:
            box = union(box, b)
        if (whole := _whole(box, lines, [*drawn, *formulas], title_size)) is not None and not any(
            area(overlap(whole, t)) > 0 for t in taken
        ):
            out.append(whole)
    return _apart(out)


def figures(
    lines: Sequence[RawLine], curved: Sequence[tuple[Box, int]], drawn: Sequence[Box], taken: Sequence[Box]
) -> list[Box]:
    """Small diagrams drawn in one go (two circles, a wave over a number
    line) with their labels. `curved` are the page's shapes with curves and
    how many strokes each has, `drawn` all its shapes; without a label it may
    be an ornament."""
    cores = [
        b for b, strokes in curved
        if strokes >= MIN_STROKES and b[2] - b[0] >= MIN_WIDTH and b[3] - b[1] >= MIN_HEIGHT
        and words_on(b, lines) <= LINE_WORDS and not any(area(overlap(b, t)) > 0 for t in taken)
    ]
    boxes = _apart(cores)
    labels = {i: box_of(ln) for i, ln in enumerate(lines) if _scrap(ln)}
    text = [box_of(ln) for ln in lines if not _scrap(ln)]
    labelled: set[int] = set()
    grown = bool(boxes)
    while grown:
        grown = False
        for k, box in enumerate(boxes):
            for d in drawn:  # the number line, a fraction's bar
                if _gap(d, box) <= LABEL_GAP and d[0] >= box[0] - STICKS_OUT and d[2] <= box[2] + STICKS_OUT:
                    if inside(d, box) < 1 and not any(area(overlap(union(d, box), t)) > 0 for t in text):
                        box, grown = union(box, d), True
            for i, at in list(labels.items()):
                near = min(range(len(boxes)), key=lambda n: _gap(at, boxes[n]))
                middle = (at[0] + at[2]) / 2
                if near != k or _gap(at, box) > at[3] - at[1] or not box[0] - 5 <= middle <= box[2] + 5:
                    continue
                if any(area(overlap(union(at, box), t)) > 0 for t in text):
                    continue
                box, grown = union(box, at), True
                labelled.add(k)
                del labels[i]
            boxes[k] = box
    return _apart([box for k, box in enumerate(boxes) if k in labelled])


def with_labels(picture: Box, lines: Sequence[RawLine]) -> Box:
    """A picture with the whole of each label its edge cuts."""
    for ln in lines:
        if _scrap(ln) and 0 < inside(box_of(ln), picture) < 1:
            picture = union(picture, box_of(ln))
    return picture


def _scrap(line: RawLine) -> bool:
    text = plain(line.text)
    if not re.search(r"[^\s.,;:()]|\.{3}", text):
        return False  # punctuation left beside a formula
    return not FORMULA.search(text) and not _LISTED.match(text) and sum(c.isalnum() for c in text) <= SCRAP


def _labels(line: RawLine, lines: Sequence[RawLine]) -> bool:
    """An item's number, its text beside it."""
    return _ITEM.fullmatch(plain(line.text)) is not None and any(
        o is not line and o.x0 >= line.x1 - 1 and o.x0 - line.x1 < 40
        and min(o.y1, line.y1) - max(o.y0, line.y0) > 0.4 * line.height for o in lines
    )


def _index(line: RawLine, lines: Sequence[RawLine]) -> bool:
    """A degree sign or an index, cut off from the line it stands in."""
    return any(
        line.font_size < LABEL_SIZE * o.font_size and o.x0 - 2 <= line.x0 <= o.x1 + 2
        and min(o.y1, line.y1) - max(o.y0, line.y0) > 0.3 * line.height for o in lines if o is not line
    )


def _letters(shape: Box, drawn: Sequence[Box]) -> bool:
    """A shape in a row of shapes of other sizes: a word drawn as outlines."""
    return any(
        max(o[0] - shape[2], shape[0] - o[2]) <= 2 and min(o[3], shape[3]) - max(o[1], shape[1]) > 0
        and max(abs(o[2] - o[0] - shape[2] + shape[0]), abs(o[3] - o[1] - shape[3] + shape[1])) > 1
        and min(o[2] - o[0], o[3] - o[1]) >= 3
        and inside(o, shape) < 0.5 and inside(shape, o) < 0.5
        for o in drawn if o is not shape
    )


def _signs(lines: Sequence[RawLine], drawn: Sequence[Box]) -> list[Box]:
    """Small shapes drawn in a line of text, where a word would stand; not a
    number's badge, nor a bullet at the start."""
    out: list[Box] = []
    for b in drawn:
        w, h = b[2] - b[0], b[3] - b[1]
        middle = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        for ln in lines:
            low, high = SIGN_MIN * ln.font_size, SIGN_MAX * ln.font_size
            if not (low <= w <= high and low <= h <= high and ln.y0 <= middle[1] <= ln.y1) or _letters(b, drawn):
                continue
            if any(area(overlap(box_of(o), b)) > 0.3 * area(b) and len(plain(o.text).strip()) <= 3 for o in lines):
                break  # it holds a number
            if ln.x0 + ln.font_size < b[0] < ln.x1 + 3 * ln.font_size:
                if not any(inside(b, o) > 0.7 for o in out):
                    out.append(b)
                break
    return out


def _drawings(lines: Sequence[RawLine], drawn: Sequence[Box], page: Box) -> list[Box]:
    """Small drawings too thin to be found as pictures: a number line."""
    return [
        b for b, n in touching([(d, 1) for d in drawn])
        if n >= MIN_STROKES and b[2] - b[0] >= MIN_WIDTH and area(b) < 0.2 * area(page)
        and words_on(b, lines) <= LINE_WORDS
    ]


def _groups(items: list[tuple[Box, str]], size: float) -> list[list[tuple[Box, str]]]:
    out: list[list[tuple[Box, str]]] = []
    for item in items:
        near = [g for g in out if any(_near(item[0], b, size) for b, _ in g)]
        out = [g for g in out if not any(g is n for n in near)]
        out.append([item, *(i for g in near for i in g)])
    return out


def _near(a: Box, b: Box, size: float) -> bool:
    return (
        max(a[0], b[0]) - min(a[2], b[2]) <= ACROSS and max(a[1], b[1]) - min(a[3], b[3]) <= DOWN * size
    )


def _whole(box: Box, lines: Sequence[RawLine], drawn: Sequence[Box], title_size: float) -> Box | None:
    """The box with all of every line and drawing it cuts; None if that is
    mostly text, or takes in a title."""
    text = median([ln.font_size for ln in lines if len(plain(ln.text).split()) >= LINE_WORDS] or [title_size])
    small = [
        box_of(ln) for ln in lines
        if ln.font_size < LABEL_SIZE * text and len(plain(ln.text).split()) <= 2
    ]
    grown = True
    while grown:
        grown = False
        for b in [box_of(ln) for ln in lines] + list(drawn):
            shared = overlap(b, box)
            level = shared[3] - shared[1] > 0.3 * (b[3] - b[1]) or b[3] - b[1] < 2 and shared[3] >= shared[1]
            if level and shared[2] >= shared[0] and union(b, box) != box:
                box = union(b, box)
                grown = True
        for b in small:
            if _gap(b, box) <= LABEL_GAP and union(b, box) != box:
                box = union(b, box)
                grown = True
    held = [ln for ln in lines if inside(box_of(ln), box) > 0.5]
    if any(ln.font_size >= title_size and not _scrap(ln) for ln in held):
        return None
    if any(_LEADER.search(plain(ln.text)) for ln in held):
        return None  # a table of contents
    if sum(len(plain(ln.text).split()) >= LINE_WORDS for ln in held) > MAX_LINES:
        return None
    if sum(len(_WORD.findall(plain(ln.text))) for ln in held) > MAX_WORDS:
        return None
    return box


def _gap(a: Box, b: Box) -> float:
    return max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3])


def _apart(boxes: list[Box]) -> list[Box]:
    out: list[Box] = []
    for box in boxes:
        while (other := next((o for o in out if area(overlap(o, box)) > 0), None)) is not None:
            out.remove(other)
            box = union(box, other)
        out.append(box)
    return out
