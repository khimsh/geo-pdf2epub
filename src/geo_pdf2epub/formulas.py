"""Formulas that a line of text can't hold, found on a page's characters.

A fraction, a root, a power or a tall bracket is printed as loose characters
at different heights and a few drawn lines. Read as text it falls to pieces,
so such a formula is cut out as one small picture and stands in the text as a
single character (models.FORMULA). "x + y = 3" stays text, unless it has a
sign whose character isn't known: then the picture is the only sure copy.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from statistics import median
from typing import Any

from .models import Box, Formula
from .shapes import union

# Brackets put together from pieces, and signs taller than a letter.
_TALL = re.compile("[\u239b-\u23b1√∑∏∫]")
_BRACKET = re.compile(r"[\u239b-\u23b1√∑∏∫()\[\]{}|]")
_PIECE = re.compile("[\u239b-\u23b1]")
# The pieces a tall bracket starts and ends with.
_FIRST, _LAST = "⎛⎞⎡⎤⎧⎫", "⎝⎠⎣⎦⎩⎭"
_GEORGIAN = re.compile("[ა-ჿᲐ-Ჿ]")
_PUNCTUATION = ".,;:"
# A sign that can't be read, and a piece of a brace lying over or under a row.
UNREAD = "\ufffd"
LYING_BRACE = "\ue000"
_RELATION = re.compile("[=<>≤≥≠≈+−±∓×⋅∪∩⊂∈]")
_SIGNS = "-–−+×*·"
# A fraction bar is this thin and this long (points).
_BAR_HEIGHT = 1.5
_BAR_MIN, _BAR_MAX = 3.0, 250.0
# What's over and under a bar fills this much of it; a table's line is longer.
_FILLED = 0.35
# An index or a power is set this much smaller, and off the line by this much
# (shares of the type size).
_SMALL = 0.8
_RAISED = 0.12
# Pieces of one formula are at most this far apart (share of the type size).
# A formula this far (share of the size) off the line of the words beside it
# belongs to that line.
_LEANING, _BESIDE = 0.35, 2.0
_MAIN_ROW = 0.7  # most of a formula is on its line
_GAP = 0.6
# The same line of text: baselines this close (points).
_LEVEL = 1.5
# A book with this many fractions, roots and tall brackets a page has formulas;
# a stray one (a line under a word) is on one page in ten of any illustrated book.
ENOUGH = 0.4


@dataclass(slots=True, eq=False)
class Glyph:
    c: str
    size: float
    x0: float
    x1: float
    base: float
    top: float
    bottom: float
    text: bool  # of the running text: Georgian, or set in a Georgian font
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @property
    def middle(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def box(self) -> Box:
        return self.x0, self.top, self.x1, self.bottom


@dataclass(slots=True, eq=False)
class _Part:
    """A formula while it's put together."""

    box: Box
    glyphs: list[Glyph]
    inner: list[Glyph] = field(default_factory=list)  # over or under a bar
    bars: list[tuple[Box, list[Glyph], list[Glyph]]] = field(default_factory=list)
    strong: bool = True  # more than an index
    unread: bool = False  # here only for a sign that can't be read


def glyph(char: dict[str, Any], c: str, size: float, text: bool) -> Glyph:
    x0, y0, x1, y1 = char["bbox"]
    base = char["origin"][1]
    if _TALL.match(c):
        return Glyph(c, size, x0, x1, base, y0, y1, text, char)
    # The box is as tall as the font's tallest letter; the ink isn't.
    return Glyph(c, size, x0, x1, base, base - 0.76 * size, base + 0.24 * size, text, char)


def _fraction(bar: Box, glyphs: Sequence[Glyph], roots: Sequence[Box] = ()) -> _Part | None:
    near = [g for g in glyphs if bar[0] - 1 <= g.middle <= bar[2] + 1]
    over = [g for g in near if -0.1 * g.size <= bar[1] - g.base <= 0.9 * g.size]
    under = [g for g in near if 0.5 * g.size <= g.base - bar[3] <= 1.5 * g.size]
    # A sign inside the lower row is a denominator's; one before it starts the
    # next step of a long division.
    first = min((g.x0 for g in under if g.c not in "+-−–"), default=0.0)
    inside = any(g.c in "+-−–" and g.x0 > first for g in under)
    rows = [] if inside else _sum_rows(bar, over, glyphs)
    if rows:
        parts = [*rows, *under]
        return _Part(_around(bar, parts), parts, list(parts), [])
    if not over or not under or any(_GEORGIAN.match(g.c) for g in over + under):
        return None
    if max(_width(over, roots), _width(under, roots)) < _FILLED * (bar[2] - bar[0]):
        return None
    parts = [*over, *under]
    return _Part(_around(bar, parts), parts, list(parts), [(bar, over, under)])


def _width(side: Sequence[Glyph], roots: Sequence[Box]) -> float:
    """How wide one side of a fraction is, with the root signs it stands under."""
    ends = [(g.x0, g.x1) for g in side]
    ends += [
        (r[0], r[2]) for r in roots
        if any(r[0] <= g.middle <= r[2] and r[1] < g.base - 0.3 * g.size and g.base <= r[3] + 1 for g in side)
    ]
    return max(x1 for _, x1 in ends) - min(x0 for x0, _ in ends)


def _sum_rows(bar: Box, over: list[Glyph], glyphs: Sequence[Glyph]) -> list[Glyph]:
    """The numbers of a written-out sum over its line, with its sign. The sign
    is halfway between the rows, or well before them; one right beside a number
    belongs to a formula, as does a number with a letter right beside it."""
    over = [g for g in over if g.c not in _SIGNS]
    if not over or not all(g.c.isdigit() for g in over):
        return []
    size, base = over[0].size, median(g.base for g in over)
    second = [
        g for g in glyphs
        if g.c.isdigit() and g.size >= 0.9 * size and 0.9 * size <= base - g.base <= 1.6 * size
        and bar[0] - 2 <= g.middle <= bar[2] + 2
    ]
    if not second or abs(max(g.x1 for g in second) - max(g.x1 for g in over)) > 0.4 * size:
        return []
    row = median(g.base for g in second)
    if any(
        g.c.isalpha() and abs(g.base - row) < 2 and min(abs(g.x0 - h.x1), abs(h.x0 - g.x1)) < 0.1 * size
        for g in glyphs for h in second
    ):
        return []
    left = min(g.x0 for g in [*over, *second])
    ends = (min(g.x0 for g in second) - 1.2 * size, max(g.x1 for g in second) + 1.2 * size)
    alone = not any(
        abs(g.base - row) < 2 and g.x1 > ends[0] and g.x0 < ends[1] and g not in second and g.c not in _SIGNS
        for g in glyphs
    )
    sign = [
        g for g in glyphs
        if g.c in _SIGNS and left - 2 * size <= g.x0 <= left + 0.5 * size
        and (0.1 < (g.base - row) / (base - row) < 0.95
             or alone and row - 2 <= g.base <= base + 2 and left - g.x1 > 0.5 * size)
    ]
    return [*over, *second, *sign[:1]] if sign else []


def _around(box: Box, glyphs: Iterable[Glyph]) -> Box:
    for g in glyphs:
        box = union(box, g.box)
    return box


def _seeds(glyphs: list[Glyph], bars: Sequence[Box], roots: Sequence[Box]) -> list[_Part]:
    out: list[_Part] = []
    for bar in bars:
        if any(abs(bar[1] - r[1]) < 1 and abs(bar[2] - r[2]) < 1 and bar[0] > r[0] + 1 for r in roots):
            continue  # a root sign's own line
        if bar[3] - bar[1] <= _BAR_HEIGHT and _BAR_MIN <= bar[2] - bar[0] <= _BAR_MAX:
            if part := _fraction(bar, glyphs, roots):
                out.append(part)
    for root in roots:
        held = [
            g for g in glyphs
            if root[0] - 1 <= g.middle <= root[2] + 1 and root[1] < g.base - 0.3 * g.size and g.base <= root[3] + 1
        ]
        if held and not any(_GEORGIAN.match(g.c) for g in held):
            out.append(_Part(_around(root, held), held))
    out += [_Part(g.box, [g]) for g in glyphs if _TALL.match(g.c)]
    return out


def _indexes(glyphs: list[Glyph]) -> list[_Part]:
    """Indexes and powers beside a letter or number that isn't Georgian."""
    out: list[_Part] = []
    small = [g for g in glyphs if not g.text and (g.c.isalnum() or g.c in "-–−+°(∞")]
    for g in small:
        for host in glyphs:
            if (
                not host.text and host is not g and g.size <= _SMALL * host.size
                and -0.3 * host.size <= g.x0 - host.x1 <= 0.35 * host.size
                and _RAISED * host.size <= abs(g.base - host.base) <= 0.8 * host.size
                and (host.c.isalnum() or host.c in ")]′|∪∩°")
            ):
                out.append(_Part(union(g.box, host.box), [host, g], strong=False))
                break
    # Digits in a Georgian font: a lowered one is an index ("1000" in base 2, β1);
    # a raised one may be a footnote's, unless its number is being reckoned with.
    digits = [g for g in glyphs if g.text and g.c in "0123456789"]
    for g in digits:
        for host in glyphs:
            letter = not host.text and host.c.isalpha() and g.base > host.base
            if (
                (letter or host.text and host.c in "0123456789")
                and g.size <= _SMALL * host.size and -0.4 * host.size <= g.x0 - host.x1 <= 0.3 * host.size
                and _RAISED * host.size <= abs(g.base - host.base) <= 0.8 * host.size
            ):
                number, index = [host] if letter else _number(host, digits), _number(g, digits)
                if g.base < host.base and not _reckoned(number, glyphs):
                    continue
                out.append(_Part(_around(g.box, number + index), number + index, strong=False))
                break
    # The lower half of an index written as a slanted fraction: log½.
    halves = [g for g in small if g.c.isdigit()]
    for part in list(out):
        one = part.glyphs[-1]
        for g in halves:
            if (
                one.c.isdigit() and abs(g.size - one.size) < 0.1 and -0.3 * g.size <= g.x0 - one.x1 <= 0.6 * g.size
                and 0.5 * g.size <= g.base - one.base <= 1.1 * g.size
            ):
                out.append(_Part(union(one.box, g.box), [one, g], strong=False))
    return out


_LIFTED = dict(zip("0123456789-–−+°∗*", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁻⁻⁺°∗*"))
_UNIT = re.compile(r"(?:^|[\W\d_])(?:[კსდმ]?მ)$")


def _lifted(glyphs: Sequence[Glyph]) -> dict[int, tuple[str, Glyph]]:
    """Raised signs in running text that are no footnote's, as they're written
    in plain text: a unit's power (მ²), 10⁶, 60°, the minutes of 12³⁰ სთ."""
    out: dict[int, tuple[str, Glyph]] = {}
    rows: dict[float, list[Glyph]] = {}
    for g in glyphs:
        rows.setdefault(round(g.base, 1), []).append(g)
    for row in rows.values():
        row.sort(key=lambda g: g.x0)
    for g in glyphs:
        if g.c not in _LIFTED:
            continue
        for host in glyphs:
            if not (
                g.size <= _SMALL * host.size and -0.3 * host.size <= g.x0 - host.x1 <= 0.3 * host.size
                and 0.25 * host.size <= host.base - g.base <= 0.6 * host.size
            ):
                continue
            row = rows[round(host.base, 1)]
            at = next(i for i, h in enumerate(row) if h is host)
            before = "".join(h.c for h in row[max(0, at - 5) : at + 1])
            after = "".join(h.c for h in row[at + 1 : at + 3])
            run = _run(g, [h for h in rows[round(g.base, 1)] if h.size == g.size and h.c in _LIFTED])
            power = _UNIT.search(before) or re.search(r"(?:^|\D)10$", before)
            if g.c in "°∗*" or power or (host.c.isdigit() and after == "სთ"):
                out.update({id(h.raw): (_LIFTED[h.c], host) for h in run})
            break
    return out


def _lowered_to_line(line: dict[str, Any], lifted: dict[int, tuple[str, Glyph]]) -> dict[str, Any]:
    """The line with its raised signs as characters of the text's own line."""
    if not any(id(c) in lifted for s in line["spans"] for c in s["chars"]):
        return line
    spans: list[dict[str, Any]] = []
    for span in line["spans"]:
        chars: list[dict[str, Any]] = []
        for char in span["chars"]:
            if id(char) in lifted:
                c, host = lifted[id(char)]
                x0, y0, x1, y1 = char["bbox"]
                x0 = host.x1 if x0 - host.x1 < 0.3 * host.size else x0
                char = {**char, "c": c, "bbox": (x0, y0, x1, y1), "origin": (x0, host.base)}
            chars.append(char)
        spans.append({**span, "chars": chars})
    return {**line, "spans": spans}


def _number(end: Glyph, digits: Sequence[Glyph]) -> list[Glyph]:
    """The digits set together with this one."""
    return _run(end, [g for g in digits if g.size == end.size and abs(g.base - end.base) < 0.5])


def _run(one: Glyph, row: Iterable[Glyph]) -> list[Glyph]:
    """The characters of a row that stand together with this one."""
    row = sorted(row, key=lambda g: g.x0)
    first = last = next(i for i, g in enumerate(row) if g is one)
    while first and row[first].x0 - row[first - 1].x1 <= 0.15 * one.size:
        first -= 1
    while last + 1 < len(row) and row[last + 1].x0 - row[last].x1 <= 0.15 * one.size:
        last += 1
    return row[first : last + 1]


def _reckoned(number: Sequence[Glyph], glyphs: Sequence[Glyph]) -> bool:
    """Whether a multiplication, plus or equals sign stands right before a number."""
    first = number[0]
    return any(
        _RELATION.match(g.c) and abs(g.base - first.base) < 0.2 * first.size
        and -0.1 * first.size <= first.x0 - g.x1 <= _GAP * first.size
        for g in glyphs
    )


def _is_unread(c: str) -> bool:
    return c == UNREAD or unicodedata.category(c) in ("Cc", "Co", "Cn")


def _unread(glyphs: list[Glyph]) -> list[_Part]:
    """Signs the text can't be trusted for: unknown ones, and those put
    together from two characters (an empty set as a zero with a stroke)."""
    out: list[_Part] = []
    for g in glyphs:
        if g.text:
            continue
        if g.c == LYING_BRACE:
            out.append(_Part(g.box, [g], strong=False))
        elif _is_unread(g.c):
            out.append(_Part(g.box, [g], strong=False, unread=True))
        elif g.c in "\\/":
            struck = [
                h for h in glyphs
                if h is not g and not h.text and h.c not in "\\/" and abs(h.base - g.base) < 0.3 * g.size
                and abs(h.middle - g.middle) < 0.15 * g.size
            ]
            if struck:
                out.append(_Part(_around(g.box, struck), [g, *struck], strong=False))
    return out


def find(glyphs: list[Glyph], bars: Sequence[Box], roots: Sequence[Box]) -> list[_Part]:
    """The page's formulas that need a picture, each with all its characters."""
    glyphs = [g for g in glyphs if not g.c.isspace()]
    parts = _joined([*_seeds(glyphs, bars, roots), *_indexes(glyphs), *_unread(glyphs)])
    for part in parts:
        _take_braced(part, glyphs)
    grown = True
    while grown:
        grown = False
        for part in parts:
            has = set(map(id, part.glyphs))
            size = max(g.size for g in part.glyphs)
            for g in glyphs:
                if id(g) in has or g.text:
                    continue
                gap = max(part.box[0] - g.x1, g.x0 - part.box[2])
                level = part.box[1] - 1 <= g.base - 0.3 * g.size <= part.box[3] + 1
                if gap <= _GAP * size and level:
                    part.glyphs.append(g)
                    part.box = union(part.box, g.box)
                    has.add(id(g))
                    grown = True
        parts = _joined(parts)
    # An unknown sign alone is a bullet or a leader; with "=" it's a formula.
    parts = [p for p in parts if not p.unread or any(_RELATION.match(g.c) for g in p.glyphs)]
    for part in parts:
        _take_words(part, glyphs)
        _take_covered(part, glyphs)
        _trim(part)
    return [p for p in parts if p.glyphs]


def _joined(parts: list[_Part]) -> list[_Part]:
    out: list[_Part] = []
    for part in parts:
        again = True
        while again:
            again = False
            for k, other in enumerate(out):
                size = max(g.size for g in part.glyphs + other.glyphs)
                apart = max(part.box[0] - other.box[2], other.box[0] - part.box[2])
                shared = min(part.box[3], other.box[3]) - max(part.box[1], other.box[1])
                least = min(part.box[3] - part.box[1], other.box[3] - other.box[1])
                same = set(map(id, part.glyphs)) & set(map(id, other.glyphs))
                if same or _one_bracket(part, other) or (apart <= 0.5 * _GAP * size and shared > 0.4 * least):
                    known = set(map(id, part.glyphs))
                    part = _Part(
                        union(part.box, other.box),
                        part.glyphs + [g for g in other.glyphs if id(g) not in known],
                        part.inner + other.inner, part.bars + other.bars, part.strong or other.strong,
                        part.unread and other.unread,
                    )
                    del out[k]
                    again = True
                    break
        out.append(part)
    return out


def _next_bracket(upper: Glyph, lower: Glyph) -> bool:
    return upper.base < lower.base and (upper.c in _LAST or lower.c in _FIRST)


def _one_bracket(a: _Part, b: _Part) -> bool:
    """Whether two parts hold pieces of one tall bracket, one over the other;
    not the end of one and the start of the next row's."""
    return any(
        abs(g.x0 - h.x0) < 1 and max(g.top, h.top) - min(g.bottom, h.bottom) < 1
        and not _next_bracket(g, h) and not _next_bracket(h, g)
        for g in a.glyphs if _PIECE.match(g.c) for h in b.glyphs if _PIECE.match(h.c)
    )


def _take_braced(part: _Part, glyphs: list[Glyph]) -> None:
    """The row a lying brace holds and its label ("n times") belong to it."""
    brace = [g for g in part.glyphs if g.c == LYING_BRACE]
    if not brace:
        return
    has = set(map(id, part.glyphs))
    left, right = min(g.x0 for g in brace), max(g.x1 for g in brace)
    size, base = brace[0].size, brace[0].base
    held = [
        g for g in glyphs
        if id(g) not in has and left - 1 <= g.middle <= right + 1 and abs(g.base - base) <= 1.3 * size
    ]
    part.glyphs += held
    part.box = _around(part.box, held)


def _take_words(part: _Part, glyphs: list[Glyph]) -> None:
    """Words between the rows a tall bracket holds ("m, if m > n") belong to it."""
    if not any(_PIECE.match(g.c) for g in part.glyphs) or len(_rows(part.glyphs)) < 2:
        return
    has = set(map(id, part.glyphs))
    part.glyphs += [
        g for g in glyphs
        if id(g) not in has and part.box[0] < g.middle < part.box[2]
        and part.box[1] < g.base - 0.3 * g.size < part.box[3]
    ]


def _take_covered(part: _Part, glyphs: list[Glyph]) -> None:
    """A sign of the text's font that the picture shows: "=" in "y = x²"."""
    has = set(map(id, part.glyphs))
    part.glyphs += [
        g for g in glyphs
        if g.text and id(g) not in has and _RELATION.match(g.c)
        and part.box[0] <= g.x0 and g.x1 <= part.box[2] and part.box[1] < g.base - 0.3 * g.size < part.box[3]
    ]


def _rows(glyphs: Iterable[Glyph]) -> Counter[int]:
    """How many full-size characters stand on each line."""
    letters = [g for g in glyphs if not _BRACKET.match(g.c)]
    size = max((g.size for g in letters), default=0.0)
    return Counter(round(g.base / _LEVEL) for g in letters if g.size > 0.9 * size)


def _trim(part: _Part) -> None:
    """Leave the sentence's own punctuation after a formula to the sentence."""
    inner = set(map(id, part.inner))
    while len(part.glyphs) > 1:
        last = max(part.glyphs, key=lambda g: g.x1)
        if last.c not in _PUNCTUATION or id(last) in inner or last.x1 < part.box[2] - 0.5:
            return
        part.glyphs.remove(last)
        rest = [g.box for g in part.glyphs] + [b for b, _, _ in part.bars]
        part.box = (part.box[0], part.box[1], max(max(b[2] for b in rest), last.x0 - 1), part.box[3])


def type_size(part: _Part) -> float:
    """The size of a formula's letters; a tall bracket is set larger."""
    letters = [g.size for g in part.glyphs if not _BRACKET.match(g.c)]
    return max(letters or [g.size for g in part.glyphs])


def baseline(part: _Part, others: Sequence[Glyph]) -> float:
    """The line of text the formula stands on; `others` are in no formula.
    A formula of several rows stands on the line of what is right beside it."""
    base, size = _own_line(part, others), type_size(part)
    beside = [
        g.base for g in others
        if 0 <= max(part.box[0] - g.x1, g.x0 - part.box[2]) <= 1.2 * size
        and g.size > _SMALL * size and part.box[1] < g.base - 0.3 * g.size < part.box[3]
    ]
    if not beside or any(abs(b - base) <= _LEVEL for b in beside):
        return base
    return min(beside, key=lambda b: abs(b - base))


def _own_line(part: _Part, others: Sequence[Glyph]) -> float:
    inner = set(map(id, part.inner))
    size = type_size(part)
    own = [
        g for g in part.glyphs
        if id(g) not in inner and g.size > 0.9 * size and not _BRACKET.match(g.c)
    ]
    rows = _rows(own).most_common(1)
    # Rows side by side in a tall bracket: the line runs through its middle.
    several = any(_PIECE.match(g.c) for g in part.glyphs) and rows and rows[0][1] < _MAIN_ROW * len(own)
    if own and not several:
        base = float(Counter(round(g.base, 1) for g in own).most_common(1)[0][0])
        # Set a little higher or lower than the words right beside it: theirs.
        beside = [
            (max(part.box[0] - g.x1, g.x0 - part.box[2]), g.base) for g in others
            if g.size > _SMALL * size and abs(g.base - base) <= _LEANING * size
        ]
        gap, line = min(beside, default=(math.inf, base))
        return line if gap <= _BESIDE * size else base
    if part.bars and not several:
        bar = max((b for b, _, _ in part.bars), key=lambda b: b[2] - b[0])
        guess = bar[1] + 0.3 * size
    else:
        guess = (part.box[1] + part.box[3]) / 2 + 0.25 * size
    near = [
        (max(part.box[0] - g.x1, g.x0 - part.box[2]), g.base) for g in others
        if g.size > _SMALL * size and abs(g.base - guess) <= 0.35 * size
    ]
    distance, base = min(near, default=(0.0, guess))
    return base if distance < 15 * size else guess


def reading(part: _Part) -> str:
    """The formula in one line, for a screen reader: "sin π/2 = 1"."""
    items: list[tuple[float, float, str]] = []
    done: set[int] = set()
    for bar, over, under in sorted(part.bars, key=lambda b: b[0][2] - b[0][0]):
        sides = ["".join(g.c for g in sorted(s, key=lambda g: g.x0) if id(g) not in done) for s in (over, under)]
        items.append((bar[0], 0, f"{sides[0]}/{sides[1]}"))
        done |= {id(g) for g in over + under}
    # What a lying brace says of its row ("n times") is read after the row.
    for brace in (g for g in part.glyphs if g.c == LYING_BRACE):
        near = [g for g in part.glyphs if id(g) not in done and abs(g.base - brace.base) <= 1.3 * brace.size]
        words = [g for g in near if _GEORGIAN.match(g.c)]
        if word := min(words, key=lambda g: abs(g.middle - brace.middle), default=None):
            label = _run(word, [g for g in near if abs(g.base - word.base) < 0.5])
            items.append((_brace_end(brace, part), 0, f" ({''.join(g.c for g in label)}) "))
            done |= set(map(id, label))
    for g in part.glyphs:
        if id(g) not in done and not _PIECE.match(g.c) and not _is_unread(g.c):
            items.append((g.x0, g.base, g.c))
    return "".join(t for _, _, t in sorted(items))


def _brace_end(brace: Glyph, part: _Part) -> float:
    """Where the pieces of a lying brace end."""
    pieces = [g for g in part.glyphs if g.c == LYING_BRACE and abs(g.base - brace.base) < 1]
    end = brace.x1
    for g in sorted(pieces, key=lambda g: g.x0):
        if g.x0 <= end + 1:
            end = max(end, g.x1)
    return end


Lines = list[dict[str, Any]]


def replace_in(
    lines: Lines, glyphs: list[Glyph], parts: list[_Part], page: int,
    name: Callable[[Formula], str], wide: bool,
) -> Lines:
    """The page's rawdict lines with each formula as one character in its line.

    PyMuPDF breaks a line of text where a formula stands. The pieces are put
    together again: with `wide`, all those on one baseline (a page of plain
    text, its words spread to fill the line); otherwise only those right
    beside a formula.
    """
    gone = {id(g.raw) for part in parts for g in part.glyphs}
    free = [g for g in glyphs if id(g.raw) not in gone and not g.c.isspace()]
    spots = [(baseline(part, free), part) for part in parts]
    lifted = _lifted(free)
    lines = [_lowered_to_line(line, lifted) for line in lines]
    pieces: list[_Piece] = []
    others: Lines = []
    for number, line in enumerate(lines):
        if tuple(line["dir"]) != (1.0, 0.0) or not (wide or _touched(line, gone, spots)):
            others.append(line)
            continue
        pieces += _words(line, number, gone)
    for base, part in spots:
        size = type_size(part)
        formula = Formula(page, part.box, base, size, reading(part))
        box = (part.box[0], base - 0.9 * size, part.box[2], base + 0.25 * size)
        char = {"c": name(formula), "bbox": box, "origin": (part.box[0], base)}
        span = {"size": size, "font": "formula", "flags": 0, "chars": [char], "bbox": box, "ascender": 0.9,
                "descender": -0.25, "color": 0}
        pieces.append(_Piece(base, box[0], box[2], size, [span], -1))

    pieces.sort(key=lambda p: p.base)
    rows: list[list[_Piece]] = []
    for piece in pieces:
        if rows and piece.base - rows[-1][0].base <= _LEVEL:
            rows[-1].append(piece)
        else:
            rows.append([piece])
    out: Lines = []
    for row in rows:
        joined: list[_Piece] = []
        for piece in sorted(row, key=lambda p: p.x0):
            last = joined[-1] if joined else None
            gap = piece.x0 - last.x1 if last else 0.0
            beside = last is not None and (wide or piece.line == last.line or -1 in (piece.line, last.line))
            if last is not None and beside and gap <= (_WIDE if wide or piece.line == last.line else 1.2) * piece.size:
                if gap > 0.15 * piece.size:
                    _add_space(last.spans, piece.x0)
                last.spans += piece.spans
                last.x1, last.line = max(last.x1, piece.x1), piece.line
            else:
                joined.append(piece)
        for whole in joined:
            boxes = [c["bbox"] for s in whole.spans for c in s["chars"]]
            box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
            out.append({"dir": (1.0, 0.0), "bbox": box, "spans": whole.spans})
    return out + others


# Words spread to fill a line are at most this far apart (share of the size).
_WIDE = 4.5


@dataclass(slots=True, eq=False)
class _Piece:
    """A word, or a formula, on its way back into a line."""

    base: float
    x0: float
    x1: float
    size: float
    spans: list[dict[str, Any]]
    line: int  # the line it was in; -1 for a formula


def _touched(line: dict[str, Any], gone: set[int], spots: Sequence[tuple[float, _Part]]) -> bool:
    """Whether a formula stands in the line or right beside it."""
    chars = [(c, s["size"]) for s in line["spans"] for c in s["chars"] if not c["c"].isspace()]
    if any(id(c) in gone for c, _ in chars):
        return True
    return any(
        abs(c["origin"][1] - base) <= _LEVEL
        and max(part.box[0] - c["bbox"][2], c["bbox"][0] - part.box[2]) <= 1.2 * size
        for c, size in chars for base, part in spots
    )


def _words(line: dict[str, Any], number: int, gone: set[int]) -> list[_Piece]:
    """A line's words without the characters in `gone`. A space may lie over a
    formula drawn there, so spaces are put back by the distance."""
    out: list[_Piece] = []
    cut = True
    for k, span in enumerate(line["spans"]):
        of = -1
        for char in span["chars"]:
            if id(char) in gone or char["c"].isspace():
                cut = True
                continue
            (x0, _, x1, _), base = char["bbox"], char["origin"][1]
            last = out[-1] if out else None
            if cut or last is None or abs(last.base - base) > _LEVEL or x0 < last.x1 - 0.5 * span["size"]:
                last = _Piece(base, x0, x1, span["size"], [], number)
                out.append(last)
                of = -1
                cut = False
            if of != k:
                last.spans.append({**span, "chars": []})
                of = k
            last.spans[-1]["chars"].append(char)
            last.x1 = max(last.x1, x1)
    return out


def _add_space(spans: list[dict[str, Any]], x1: float) -> None:
    last = spans[-1]["chars"][-1]
    box = last["bbox"]
    space = {"c": " ", "bbox": (box[2], box[1], x1, box[3]), "origin": (box[2], last["origin"][1])}
    spans[-1] = {**spans[-1], "chars": [*spans[-1]["chars"], space]}
