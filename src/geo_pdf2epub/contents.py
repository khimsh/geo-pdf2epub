"""Chapters from the book's printed table of contents.

The contents page is the book's own word on its chapters: "title ..... 12".
Its entries are read, and each is matched to its title in the text near the
page it names. That finds chapters set in any style, and tells them from
labels that only look like chapter titles.

Printed page numbers rarely equal the PDF's (covers aren't counted), so the
difference is worked out first, from the titles found word for word.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Container
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

from .bookmarks import norm
from .clean import Y_TOLERANCE, body_font_size
from .messages import note
from .models import Bookmark, Note, NoteKind, RawLine, plain

# "title ........ 12": dots or ellipses, in any mix, then the page number.
_ENTRY = re.compile(
    r"(?P<title>.*?)\s*(?:…|\.\s?\.\s?\.)[.…\s]*(?P<page>\d{1,4})\s*", re.DOTALL
)
# A title that nearly fills its line leaves room for a dot or two.
_FEW_DOTS = re.compile(r"(?P<title>.*?)\s+\.[.\s]*(?P<page>\d{1,4})\s*", re.DOTALL)
# The number before a title: "1.", "§12.", "32.", "IV.".
_LABEL = re.compile(r"^\W*(?:\d{1,3}|[IVXLC]+)(?:[.)]\s*|\s+|$)")
_LEAD = re.compile(r"(?:\d{1,3}|[IVXLC]+|თავი|ნაწილი)\.?")
_ORDINAL = re.compile(r"(თავი|ნაწილი)\s*(\d{1,3})(?:-ლი)?\.?")
_HEAD = ("სარჩევი", "შინაარსი")
# A page with this many entries is a contents page.
_MIN_ENTRIES = 3
# Titles found word for word that must agree on the page difference.
_MIN_VOTES = 2
# With this share of the entries found, the contents are the book's chapters.
_MIN_FOUND = 0.6
# A title in the text may differ a little: a typo, another ending.
_SAME = 0.85
_MAX_LINES = 4  # a title wrapped over this many lines at most
# A list may put the kind of piece first ("თეორია. დიალოგი"), in a word or two...
_KIND_WORDS = 2
# ...and the author last. The title alone, this long (letters), is then looked
# for in type this much larger than the body's (points).
_MIN_OPENING = 4
_LARGER = 1.5
# Entries starting this much further right are a level deeper.
_INDENT = 8.0


@dataclass(slots=True)
class _Entry:
    title: str  # without its number
    label: str
    page: int  # as printed
    x0: float  # where the title starts, after the number
    label_x0: float


def _split_label(text: str) -> tuple[str, str]:
    m = _LABEL.match(text)
    return (text[: m.end()].strip(), text[m.end() :].strip()) if m else ("", text.strip())


def _join(parts: list[str]) -> str:
    """Lines of one title as one text; words divided at line ends put together."""
    text = ""
    for part in parts:
        if re.search(r"\w[-\u00ad]$", text):
            text = text[:-1] + part
        else:
            text = f"{text} {part}".strip()
    return text


def _columns(lines: list[RawLine]) -> list[tuple[float, list[RawLine]]]:
    """A contents page's lines by column, each with how far right of the first
    it is: entries side by side, each with its own page number, are in
    different columns."""
    spans: list[tuple[float, float, int]] = []  # left, right, entries
    for x0, x1 in sorted(
        (ln.x0, ln.x1) for ln in lines if _ENTRY.fullmatch(plain(ln.text).strip()) is not None
    ):
        if spans and x0 < spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], x1), spans[-1][2] + 1)
        else:
            spans.append((x0, x1, 1))
    if any(n < _MIN_ENTRIES for _, _, n in spans):
        return [(0.0, lines)]
    columns: list[list[RawLine]] = [[] for _ in spans]
    for line in lines:
        middle = (line.x0 + line.x1) / 2
        nearest = min(range(len(spans)), key=lambda k: max(spans[k][0] - middle, middle - spans[k][1]))
        columns[nearest].append(line)
    return [(span[0] - spans[0][0], column) for span, column in zip(spans, columns)]


def _rows(lines: list[RawLine]) -> list[list[RawLine]]:
    """A page's lines, those side by side together ("32." and its title)."""
    rows: list[list[RawLine]] = []
    for line in sorted(lines, key=lambda ln: (ln.y0 + ln.y1) / 2):
        middle = (line.y0 + line.y1) / 2
        if rows and any(ln.y0 < middle < ln.y1 for ln in rows[-1]):
            rows[-1].append(line)
        else:
            rows.append([line])
    return [sorted(row, key=lambda ln: ln.x0) for row in rows]


def _read(lines: list[RawLine]) -> tuple[list[_Entry], dict[int, tuple[float, float]]]:
    """The entries of the table of contents, and where it is: page -> its
    top and bottom."""
    by_page: defaultdict[int, list[RawLine]] = defaultdict(list)
    for line in lines:
        by_page[line.page].append(line)
    entries: list[_Entry] = []
    pages: dict[int, tuple[float, float]] = {}
    for page, found in by_page.items():
        if sum(_ENTRY.fullmatch(plain(ln.text).strip()) is not None for ln in found) < _MIN_ENTRIES:
            continue
        top: float | None = None
        pending: list[RawLine] = []  # a title's lines before the one with dots
        bottom = 0.0
        rows = [(x, row) for x, column in _columns(found) for row in [[], *_rows(column)]]
        for across, row in rows:
            if not row:  # the next column
                pending = []
                continue
            text = " ".join(plain(ln.text).strip() for ln in row)
            m = _ENTRY.fullmatch(text) or _FEW_DOTS.fullmatch(text)
            if m is None:
                if norm(text) in _HEAD:
                    pending = []
                    top = row[0].y0
                else:
                    if _LABEL.match(text):
                        pending = []  # a numbered title starts afresh
                    pending += row
                continue
            if _LABEL.match(text):
                pending = []
            title = _join([*(plain(ln.text).strip() for ln in pending), m["title"].strip()])
            first = (pending or row)[0]
            top = first.y0 if top is None else min(top, first.y0)
            bottom = max(bottom, row[0].y1)
            pages[page] = (top, bottom)
            label, title = _split_label(title)
            x0 = first.x0
            if label:
                beside = [ln for ln in row if ln is not first]
                alone = not pending and _split_label(plain(first.text).strip())[1] == ""
                x0 = beside[0].x0 if alone and beside else x0 + (len(label) + 0.5) * first.font_size / 2
            if norm(title):
                entries.append(_Entry(title, label, int(m["page"]), x0 - across, first.x0 - across))
            pending = []
    return entries, pages


def _key(text: str) -> str:
    """A title for comparing: no number, spaces or punctuation."""
    return norm(_split_label(text)[1]).replace(" ", "")


def _without_kind(title: str) -> str | None:
    """A title without the word for its kind: "გრამატიკა. ზმნა" -> "ზმნა"."""
    kind, dot, rest = title.partition(". ")
    return rest if dot and _key(rest) and len(kind.split()) <= _KIND_WORDS else None


def _opens(heading: str, entry: str) -> bool:
    """Whether a heading (as a key) is the entry's title without what the list
    adds after it, the author's name: "ნისლები" of "ნისლები გიორგი ლეონიძე"."""
    return len(heading) >= _MIN_OPENING and entry.startswith(heading)


def _page_shift(entries: list[_Entry], lines: list[RawLine], skip: Container[int]) -> int | None:
    """PDF page index minus printed page number, by most titles."""
    where: defaultdict[str, set[int]] = defaultdict(set)
    headings: defaultdict[str, set[int]] = defaultdict(set)
    large = _heading_size(lines)
    for line in lines:
        if line.page not in skip:
            key = _key(plain(line.text).strip())
            where[key].add(line.page)
            if line.font_size >= large:
                headings[key].add(line.page)

    def pages(entry: _Entry) -> set[int]:
        key, short = _key(entry.title), _without_kind(entry.title)
        found = where.get(key, set()) | (where.get(_key(short), set()) if short else set())
        return found.union(*(on for h, on in headings.items() if _opens(h, key)))

    votes = Counter(shift for e in entries for shift in {page - e.page for page in pages(e)})
    if not votes:
        return None
    # Between equals, the smaller difference: a repeated title votes for many.
    shift, n = max(votes.items(), key=lambda v: (v[1], -abs(v[0])))
    return shift if n >= _MIN_VOTES else None


def _heading_size(lines: list[RawLine]) -> float:
    """Type this large is a heading's."""
    return body_font_size(lines) + _LARGER


def _levels(entries: list[_Entry]) -> list[int]:
    """1 for the entries furthest left, 2 for those indented under them...

    Titles are compared by where their words start. Where that is the same,
    numbers set further left ("4" and "32.") are a level up. A list opens at
    its top level, so entries further left than the first one (set off with
    an icon, or with a hanging number) are no higher than it.
    """

    def steps(values: list[float]) -> list[int]:
        out: dict[float, int] = {}
        level, last = 0, None
        for x in sorted(set(values)):
            if last is None or x - last > _INDENT:
                level, last = level + 1, x
            out[x] = level
        first = out[values[0]]
        return [max(1, out[x] - first + 1) for x in values]

    by_title = steps([e.x0 for e in entries])
    if len(set(by_title)) > 1 or not all(e.label for e in entries):
        return by_title
    return steps([e.label_x0 for e in entries])


@dataclass(slots=True)
class Contents:
    """A book's lines once its printed contents are used up."""

    lines: list[RawLine]  # each listed title on one line, the list itself gone
    titles: dict[int, Bookmark]  # line index -> the title that line is


def use(lines: list[RawLine]) -> tuple[Contents | None, list[Note]]:
    """Find the titles the printed contents list, and leave the list out.

    The list's page numbers mean nothing in an EPUB, which has contents of
    its own. None when the book has no such list, or too little of it is
    found in the text to trust it.
    """
    entries, pages = _read(lines)
    if len(entries) < _MIN_ENTRIES:
        return None, []
    shift = _page_shift(entries, lines, pages)
    if shift is None:
        return None, []
    on_page: defaultdict[int, list[int]] = defaultdict(list)
    for i, line in enumerate(lines):
        if line.page not in pages:
            on_page[line.page].append(i)

    spans: dict[int, tuple[list[int], Bookmark]] = {}  # first line -> lines, title
    taken: set[int] = set()
    large = _heading_size(lines)
    missing: list[Note] = []
    unlisted: defaultdict[str, list[int]] = defaultdict(list)  # numbers the list doesn't have
    for entry, level in zip(entries, _levels(entries)):
        spots = [i for p in (0, 1, -1) for i in on_page[entry.page + shift + p] if i not in taken]
        span = _find(entry, lines, spots, large) or _by_number(
            entry, lines, [i for i in on_page[entry.page + shift] if i not in taken], large
        )
        if span is None:
            missing.append(
                note(max(0, entry.page + shift), NoteKind.HEADING, "contents.not_found", entry.title)
            )
            continue
        numbered = _numbered(entry, lines, span)
        first = plain(lines[numbered[0]].text).strip()
        if len(numbered) > 1 and not entry.label and first.isdigit() and not re.search(r"\d", entry.title):
            unlisted[first].append(numbered[0])
        spans[numbered[0]] = (numbered, Bookmark(level, _title(entry, lines, numbered), lines[span[0]].page))
        taken.update(numbered)
    for places in unlisted.values():
        if len(places) < _MIN_ENTRIES:
            continue
        # One number before several titles is a tab on the page's edge.
        for at in places:
            (span, mark) = spans.pop(at)
            words = _title(_Entry("", "", 0, 0, 0), lines, span[1:])
            spans[span[1]] = (span[1:], replace(mark, title=words))
    if len(spans) < _MIN_FOUND * len(entries):
        return None, []
    taken |= _banners(lines, [[lines[i] for i in span] for span, _ in spans.values()], taken)

    out = Contents([], {})
    for i, line in enumerate(lines):
        if i in spans:
            span, mark = spans[i]
            parts = [lines[k] for k in span]
            main = max(parts, key=lambda ln: len(ln.text))
            out.titles[len(out.lines)] = mark
            out.lines.append(replace(
                main, text=mark.title, x0=min(ln.x0 for ln in parts), x1=max(ln.x1 for ln in parts),
                y0=min(ln.y0 for ln in parts), y1=max(ln.y1 for ln in parts),
            ))
        elif i not in taken and not (line.page in pages and _in_list(line, pages[line.page])):
            out.lines.append(line)
    names = "; ".join(m.title for _, m in list(spans.values())[:3]) + " …"
    summary = note(min(pages), NoteKind.HEADING, "contents", names, used=len(spans), total=len(entries))
    return out, [summary, *missing]


def _banners(lines: list[RawLine], titles: list[list[RawLine]], taken: set[int]) -> set[int]:
    """Lines that repeat a chapter's title at the same spot on its later pages:
    a running header, on too few pages for clean.py to see."""
    starts: defaultdict[str, list[RawLine]] = defaultdict(list)
    for title in titles:
        for line in title:
            if len(_key(plain(line.text))) >= _MIN_OPENING:
                starts[_key(plain(line.text))].append(line)
    return {
        i
        for i, line in enumerate(lines)
        if i not in taken
        and any(
            line.page > first.page
            and abs(line.y0 - first.y0) <= Y_TOLERANCE
            and line.font_size < first.font_size + 0.5
            for first in starts.get(_key(plain(line.text)), ())
        )
    }


def _in_list(line: RawLine, extent: tuple[float, float]) -> bool:
    return extent[0] <= (line.y0 + line.y1) / 2 <= extent[1]


def _title(entry: _Entry, lines: list[RawLine], span: list[int]) -> str:
    """The title as the text has it, its number and words on one line."""
    parts = [plain(lines[i].text).strip() for i in span]
    lead = ""  # "5" / "თავი", each on a line of its own above the title
    while len(parts) > 1:
        if _LEAD.fullmatch(parts[0]):
            lead += f"{parts.pop(0).rstrip('.')}. "
        elif m := _ORDINAL.fullmatch(parts[0]):  # "თავი1-ლი", "თავი5" with a raised "მე-"
            lead += f"{m[1]} {m[2]}. "
            parts = [p for p in parts[1:] if p != "მე-"]
        else:
            break
    title = _join(parts)
    if len(parts) > 1 and _key(title) == _key(entry.title):
        # Put together from pieces: the list has it whole, with the
        # punctuation and hyphens the line ends hide.
        title = f"{_split_label(title)[0]} {entry.title}".strip()
    return lead + title


def _find(
    entry: _Entry, lines: list[RawLine], spots: list[int], large: float
) -> list[int] | None:
    """The lines that make up the entry's title, the closest match first;
    failing that, a heading that is the title without the list's additions."""
    short = _without_kind(entry.title)
    whole = _match(_key(entry.title), lines, spots)
    if whole and short and lines[whole[0]].font_size < large:
        # Perhaps only named in a chapter's own list of what's in it.
        heading = _match(_key(short), lines, [i for i in spots if lines[i].font_size >= large])
        whole = heading or whole
    return (
        whole
        or (_match(_key(short), lines, spots) if short else None)
        or _opening(_key(entry.title), lines, spots, large)
        or (_opening(_key(short), lines, spots, large) if short else None)
    )


def _by_number(entry: _Entry, lines: list[RawLine], spots: list[int], large: float) -> list[int] | None:
    """The one heading on the listed page that opens with the listed number and
    "თავი", when the book words it differently from its own list."""
    number = [i for i in spots if entry.label and lines[i].font_size >= large
              and norm(lines[i].text) == norm(entry.label)]
    kind = [i for i in spots if lines[i].font_size >= large and norm(lines[i].text) in ("თავი", "ნაწილი")]
    if len(number) != 1 or len(kind) != 1:
        return None
    titles = [i for i in spots if i not in (*number, *kind) and lines[i].font_size >= large
              and re.search(r"[ა-ჰ]{2}", lines[i].text)]
    if not titles:
        return None
    first = max(titles, key=lambda i: (lines[i].font_size, -i))
    span = [first]
    while span[-1] + 1 in titles and _continues(lines[span[-1]], lines[span[-1] + 1]):
        span.append(span[-1] + 1)
    return [*number, *kind, *span]


def _continues(above: RawLine, line: RawLine) -> bool:
    """The next line of the same heading."""
    return (
        line.page == above.page
        and abs(line.font_size - above.font_size) < 0.5
        and 0 < line.y0 - above.y0 <= 2 * line.font_size
    )


def _opening(target: str, lines: list[RawLine], spots: list[int], large: float) -> list[int] | None:
    """The heading the listed title opens with, the longest one."""
    best: tuple[int, list[int]] | None = None
    for start in spots:
        if lines[start].font_size < large or (start and _continues(lines[start - 1], lines[start])):
            continue
        end = start + 1
        while end < len(lines) and _continues(lines[end - 1], lines[end]):
            end += 1
        key = _key(_join([plain(ln.text).strip() for ln in lines[start:end]]))
        if _opens(key, target) and (best is None or len(key) > best[0]):
            best = (len(key), list(range(start, end)))
    return best[1] if best else None


def _match(target: str, lines: list[RawLine], spots: list[int]) -> list[int] | None:
    best: tuple[float, float, list[int]] | None = None
    for start in spots:
        parts: list[str] = []
        for i in range(start, min(start + _MAX_LINES, len(lines))):
            if lines[i].page != lines[start].page:
                break
            parts.append(plain(lines[i].text).strip())
            text = _key(_join(parts))
            if len(text) > len(target) / _SAME + 1:
                break
            if min(len(text), len(target)) < _SAME * max(len(text), len(target)) - 1:
                continue
            same = 1.0 if text == target else SequenceMatcher(None, text, target, False).ratio()
            if same >= _SAME and (best is None or (same, lines[start].font_size) > best[:2]):
                best = (same, lines[start].font_size, list(range(start, i + 1)))
    if best is None:
        return None
    return best[2]


def _numbered(entry: _Entry, lines: list[RawLine], span: list[int]) -> list[int]:
    """The title's lines with its number, when that is a line of its own:
    right before or after the title ("32"), or beside it ("§26.", then the
    pieces of a formula)."""
    number = norm(entry.label)
    first = lines[span[0]]
    for away in (1, 2, 3):
        for i in (span[0] - away, span[-1] + away):
            if not number or not 0 <= i < len(lines) or lines[i].page != first.page:
                continue
            beside = lines[i].y0 < first.y1 and lines[i].y1 > first.y0
            if norm(lines[i].text) == number and (away == 1 or beside):
                return list(range(min(i, span[0]), max(i, span[-1]) + 1))
    return span
