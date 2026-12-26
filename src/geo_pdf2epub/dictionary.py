"""Chapters of a dictionary: its letters, and the sections it lists.

A dictionary sets each letter alone and centered above its entries, in body
type, so nothing but the alphabet tells it from ordinary text: a long run of
such lines in alphabetical order is a dictionary's. Its sections
("ფიგურალური სიტყვა-თქმანი") look like body text as well; they are read from
the printed table of contents and matched to their title lines.

Only used for books whose bookmarks name no chapters.
"""

from __future__ import annotations

import re

from .bookmarks import norm
from .messages import note
from .models import Bookmark, Note, NoteKind, RawLine, plain

# Letters in a row, in alphabetical order, that make a dictionary. Decorated
# first letters of chapters don't line up like this.
MIN_LETTERS = 10
# How far a letter's middle may be from the text's, in points.
_OFF_CENTER = 10.0
_LETTER = re.compile(r"[ა-ჰ]")
# Unicode keeps the archaic letters after ჰ, so ა-ჰ is alphabetical.

# "1. განმარტებითი ლექსიკონი.........3": title, dots, page number.
_ENTRY = re.compile(r"(?P<title>.*?)\s*(?:\.\s?){4,}\s*(?P<page>\d+)")
_NUMBER = re.compile(r"^\d+[.)]\s*")
# A title's page in the PDF may be this far from its printed number: covers
# and title pages are often not counted.
_PAGE_SLACK = 20


def chapter_lines(lines: list[RawLine]) -> tuple[dict[int, Bookmark], list[Note]]:
    """Lines where a dictionary's sections (level 1) and letters (level 2) start."""
    letters = _letters(lines)
    if not letters:
        return {}, []
    sections = _sections(lines)
    marks = {i: Bookmark(2, plain(lines[i].text).strip(), lines[i].page) for i in letters}
    marks |= {i: Bookmark(1, title, lines[i].page) for i, title in sections.items()}
    found = note(
        lines[letters[0]].page,
        NoteKind.HEADING,
        "dictionary",
        ", ".join(marks[i].title for i in sorted(marks)),
        letters=len(letters),
        sections=len(sections),
    )
    return dict(sorted(marks.items())), [found]


def _letters(lines: list[RawLine]) -> list[int]:
    """The longest run of centered single letters in alphabetical order."""
    texts = [ln for ln in lines if len(plain(ln.text).strip()) > 1]
    if not texts:
        return []
    # The middle of the text block, from its edges: entries hang ("აბდალ-ი" at
    # the margin, the lines under it indented), so most lines sit off center.
    left = sorted(ln.x0 for ln in texts)[len(texts) // 10]
    right = sorted(ln.x1 for ln in texts)[-1 - len(texts) // 10]
    middle = (left + right) / 2
    best: list[int] = []
    run: list[int] = []
    last = ""
    for i, line in enumerate(lines):
        text = plain(line.text).strip()
        if not _LETTER.fullmatch(text) or abs((line.x0 + line.x1) / 2 - middle) > _OFF_CENTER:
            continue
        run = [*run, i] if text > last else [i]
        last = text
        best = max(best, run, key=len)
    return best if len(best) >= MIN_LETTERS else []


def _sections(lines: list[RawLine]) -> dict[int, str]:
    """Title lines of the sections in the printed table of contents."""
    entries: list[tuple[str, int]] = []  # title's first line, printed page
    listed: list[int] = []  # lines of the table of contents
    for i, line in enumerate(lines):
        m = _ENTRY.fullmatch(plain(line.text).strip())
        if not m:
            continue
        first = i
        title = m["title"]
        above = plain(lines[i - 1].text).strip() if i else ""
        if not _NUMBER.match(title) and _NUMBER.match(above) and not _ENTRY.fullmatch(above):
            first, title = i - 1, above  # a title on two lines, numbered on the first
        entries.append((norm(_NUMBER.sub("", title)), int(m["page"])))
        listed += [first, i]
    if not entries:
        return {}

    found: dict[int, str] = {}
    for title, printed in entries:
        spots = [
            i
            for i, line in enumerate(lines)
            if title and i not in listed and norm(line.text) == title
            and abs(line.page + 1 - printed) <= _PAGE_SLACK
        ]
        if spots:
            hit = min(spots, key=lambda i: abs(lines[i].page + 1 - printed))
            found[hit] = plain(lines[hit].text).strip()
    top = listed[0] - 1  # "სარჩევი" or "შინაარსი" above the list itself
    if top >= 0 and norm(lines[top].text) in ("სარჩევი", "შინაარსი"):
        found[top] = plain(lines[top].text).strip()
    return found
