"""Rejoin letter-spaced words: "პ ი რ ვ ე ლ ი" -> "პირველი".

Books digitized in Word often emphasize a word by spacing out its letters
with real spaces. Left so, the word can't be searched, looked up or
hyphenated by a reader. Such runs are joined back into words and marked
SPACED, which epub.py shows with light letter spacing, so the emphasis
stays.

A run is three or more single Georgian letters separated by spaces;
ordinary text never has that (initials have dots, list letters commas).
Inside a run, a double space is a word break; the run ends before a
normal word: "უ ფ რ ო რთული" -> "უფრო რთული".
"""

from __future__ import annotations

import re
from dataclasses import replace

from .models import SPACED_OFF, SPACED_ON, STYLE_CHARS, Note, NoteKind, RawLine, plain

_MARKS = f"[{STYLE_CHARS}]*"
_LETTER = "[ა-ჰ]"
# A letter, then at least two more, each after spaces (style markers may sit
# around the spaces); not glued to a longer word on either side.
_RUN = re.compile(
    rf"(?<![\wა-ჰ]){_LETTER}(?:{_MARKS}[ \t]+{_MARKS}{_LETTER}){{2,}}(?![\wა-ჰ])"
)


def join_spaced(text: str) -> tuple[str, list[str]]:
    """Text with letter-spaced runs joined and marked; and the joined words."""
    words: list[str] = []

    def join(m: re.Match[str]) -> str:
        joined = " ".join(re.sub(r"\s", "", w) for w in re.split(r"\s{2,}", m.group()))
        words.append(plain(joined))
        return f"{SPACED_ON}{joined}{SPACED_OFF}"

    return _RUN.sub(join, text), words


def join_spaced_lines(lines: list[RawLine]) -> tuple[list[RawLine], list[Note]]:
    out: list[RawLine] = []
    notes: list[Note] = []
    for line in lines:
        text, words = join_spaced(line.text)
        if words:
            line = replace(line, text=text)
            notes += [
                Note(page=line.page, kind=NoteKind.OTHER, context=w,
                     decision="letter-spaced word joined, kept as emphasis")
                for w in words
            ]
        out.append(line)
    return out, notes
