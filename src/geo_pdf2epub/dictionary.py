"""The letters of a dictionary or glossary as chapters.

A dictionary sets each letter alone and centered above its entries, in body
type, so nothing but the alphabet tells it from ordinary text: a long run of
such lines in alphabetical order is a dictionary's.
"""

from __future__ import annotations

import re

from .messages import note
from .models import Bookmark, Note, NoteKind, RawLine, plain

# Letters in a row, in alphabetical order, that make a dictionary. Decorated
# first letters of chapters don't line up like this.
MIN_LETTERS = 10
# How far a letter's middle may be from the text's, in points.
_OFF_CENTER = 10.0
_LETTER = re.compile(r"[ა-ჰ]")
# Unicode keeps the archaic letters after ჰ, so ა-ჰ is alphabetical.


def letter_lines(lines: list[RawLine], level: int = 1) -> tuple[dict[int, Bookmark], list[Note]]:
    """Lines where a dictionary's letters start: line index -> bookmark."""
    letters = _letters(lines)
    if not letters:
        return {}, []
    marks = {i: Bookmark(level, plain(lines[i].text).strip(), lines[i].page) for i in letters}
    names = ", ".join(m.title for m in marks.values())
    return marks, [note(lines[letters[0]].page, NoteKind.HEADING, "dictionary", names, n=len(marks))]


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
