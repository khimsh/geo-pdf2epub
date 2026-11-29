"""Remove running headers, footers and page numbers (milestone 3)."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from statistics import median

from .messages import note
from .models import Note, NoteKind, RawLine, is_scene_mark, plain

# How many lines from the top/bottom edge of a page can be furniture
# (e.g. a running header and a page number on separate lines).
EDGE_DEPTH = 2
# A text must repeat at the page edge on at least this many pages to count
# as a running header/footer.
MIN_REPEATS = 3
# Repeats must sit at roughly the same height (PDF points).
Y_TOLERANCE = 4.0

_PAGE_NUMBER = re.compile(r"[-–—\s]*(\d{1,4}|[ivxlcdm]{1,7})[-–—\s]*", re.IGNORECASE)
_DIGITS = re.compile(r"\d+")
_TRIM = " \t-–—|·."


def _furniture_key(text: str) -> str:
    """Text with page numbers stripped, so "12 სიყვარული" == "13 სიყვარული"."""
    return " ".join(_DIGITS.sub(" ", plain(text)).split()).strip(_TRIM)


# Numbers this much larger than the body are chapter numbers, never page numbers.
LARGER_NUMBER = 1.5


def _page_offset(lines: list[RawLine], edges: list[tuple[str, list[int]]]) -> int | None:
    """Printed page number - page index, if most edge numbers agree on it."""
    offsets: Counter[int] = Counter()
    for _, idxs in edges:
        for i in idxs:
            text = plain(lines[i].text).strip()
            if text.isdigit():
                offsets[int(text) - lines[i].page] += 1
    if not offsets:
        return None
    offset, count = offsets.most_common(1)[0]
    return offset if count >= MIN_REPEATS else None


# A running header repeats on pages this close together (every page, or
# every other one for left/right headers), and on at least this share of
# the pages from its first to its last.
NEAR_PAGES = 2
HEADER_DENSITY = 0.4
# In books longer than this, three pages are too few to tell: five.
LONG_BOOK_PAGES = 50
MIN_REPEATS_LONG = 5


def _runs_on(pages: list[int], least: int = MIN_REPEATS) -> bool:
    """Repeats like a running header: on MIN_REPEATS pages close together,
    and on most pages of its stretch (half of them for left/right headers).

    Text repeated far apart is something else: each play's "მოქმედება
    პირველი" at the top of a page, hundreds of pages apart, is a title;
    "ჰამლეტ:" opening 19 of Hamlet's 180 pages is a speaker.
    """
    if len(pages) < least:
        return False
    near = sum(1 for a, b in zip(pages, pages[1:]) if b - a <= NEAR_PAGES)
    span = pages[-1] - pages[0] + 1
    return near >= least - 1 and len(pages) >= HEADER_DENSITY * span


def body_font_size(lines: list[RawLine]) -> float:
    sizes: Counter[float] = Counter()
    for line in lines:
        sizes[round(line.font_size, 1)] += len(line.text)
    return sizes.most_common(1)[0][0]


def _is_page_number(line: RawLine, body_size: float, offset: int | None) -> bool:
    """A page number: a number in body size, or a bit larger when it counts up
    with the pages (`offset` = printed number - page index, shared by most).

    Clearly larger numbers are chapter headings ("1", "IV"), and so is a
    slightly larger one that doesn't follow the page count.
    """
    text = plain(line.text).strip()
    if _PAGE_NUMBER.fullmatch(text) is None or line.font_size >= body_size + LARGER_NUMBER:
        return False
    if line.font_size <= body_size + 0.5:
        return True
    return offset is not None and text.isdigit() and int(text) - line.page == offset


def remove_page_furniture(lines: list[RawLine]) -> tuple[list[RawLine], list[Note]]:
    """Drop blank lines, page numbers and running headers/footers.

    A running header/footer is a line near the top or bottom edge whose text
    (ignoring digits) repeats at about the same height on MIN_REPEATS+ pages
    close together (`_runs_on`).
    Each removed header/footer text and the page numbers get one summary
    Note, so the report shows what was dropped.
    """
    lines = [line for line in lines if line.text.strip()]
    if not lines:
        return [], []
    body_size = body_font_size(lines)

    pages: dict[int, list[int]] = defaultdict(list)
    for i, line in enumerate(lines):
        pages[line.page].append(i)
    least = MIN_REPEATS_LONG if len(pages) > LONG_BOOK_PAGES else MIN_REPEATS
    # Per page: indices from the top edge inward, and from the bottom edge inward.
    edges: list[tuple[str, list[int]]] = []
    for idxs in pages.values():
        idxs.sort(key=lambda i: lines[i].y0)
        edges.append(("top", idxs[:EDGE_DEPTH]))
        edges.append(("bottom", idxs[::-1][:EDGE_DEPTH]))

    # Find texts that repeat at the page edge.
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for side, idxs in edges:
        for i in idxs:
            key = _furniture_key(lines[i].text)
            if key:
                groups[(side, key)].append(i)
    furniture: dict[int, tuple[str, str]] = {}  # line index -> group key
    for gkey, idxs in groups.items():
        if is_scene_mark(gkey[1]):
            # "* * *" at the top of many pages: sections that start on a new
            # page, not a running header. paragraphs.py makes scene breaks.
            continue
        y = median(lines[i].y0 for i in idxs)
        at_y = [i for i in idxs if abs(lines[i].y0 - y) <= Y_TOLERANCE]
        if _runs_on(sorted({lines[i].page for i in at_y}), least):
            for i in at_y:
                furniture[i] = gkey

    # Walk inward from each edge, dropping furniture until real text starts.
    offset = _page_offset(lines, edges)
    drop: set[int] = set()
    page_numbers: list[int] = []
    for _, idxs in edges:
        for i in idxs:
            if i in furniture:
                drop.add(i)
            elif _is_page_number(lines[i], body_size, offset):
                drop.add(i)
                page_numbers.append(i)
            else:
                break

    notes: list[Note] = []
    dropped_groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i in drop:
        if i in furniture:
            dropped_groups[furniture[i]].append(i)
    for (side, _), idxs in dropped_groups.items():
        idxs.sort()
        first = lines[idxs[0]]
        y = median(lines[i].y0 for i in idxs)
        notes.append(
            note(
                first.page,
                NoteKind.HEADER_FOOTER,
                "clean.edge",
                plain(first.text).strip(),
                side=side,
                n=len(idxs),
                y=y,
            )
        )
    if page_numbers:
        nums = sorted(set(page_numbers))
        sample = ", ".join(plain(lines[i].text).strip() for i in nums[:5])
        notes.append(
            note(
                lines[nums[0]].page,
                NoteKind.HEADER_FOOTER,
                "clean.page_numbers",
                sample + (" …" if len(nums) > 5 else ""),
                n=len(nums),
            )
        )

    kept = [line for i, line in enumerate(lines) if i not in drop]
    return kept, notes
