"""Poems set in body-size type, inside the running text.

A poem shows up as a run of lines that don't reach the right margin, start
at the same position and aren't dialogue. Consecutive one-sentence
paragraphs look the same, but there every line ends with a full stop; in a
poem most lines end with a comma, a word or an ellipsis.
"""

from __future__ import annotations

from collections.abc import Callable

from .models import FOOTNOTE_REF, RawLine, is_scene_mark, plain

# A line reaching this close to the right margin (fraction of the text
# width) is a full prose line, not verse.
FULL_LINE = 0.02
MIN_LINES = 3
# Lines of one poem start within this many points of each other.
X_TOLERANCE = 3.0
# A gap up to this many line spacings stays in the poem (a stanza break).
MAX_GAP = 2.5
# At least this share of lines must end without a full stop.
MIN_OPEN_ENDINGS = 0.5

_CLOSERS = "»“”\"')]"


def open_ending(text: str) -> bool:
    """Does the line end without closing a sentence ("წყალია,", "და", "მთლად...")?"""
    end = FOOTNOTE_REF.sub("", plain(text)).strip().rstrip(_CLOSERS)
    if end.endswith(("...", "…")):
        return True
    return not end.endswith((".", "!", "?"))


# A short line right after a poem, starting this far right of it (fraction
# of the text width), is its source: "(ციხის სიმღერა)".
ATTRIBUTION_SHIFT = 0.2
ATTRIBUTION_MAX_CHARS = 60


def attribution_after(
    lines: list[RawLine], run: list[int], *, width: float, spacing: float
) -> int | None:
    """Index of a centered or right-aligned source line right after a poem."""
    j = run[-1] + 1
    if j >= len(lines):
        return None
    last, ln = lines[run[-1]], lines[j]
    text = plain(ln.text).strip()
    if (
        ln.page == last.page
        and ln.y0 - last.y0 <= MAX_GAP * spacing
        and ln.x0 >= lines[run[0]].x0 + ATTRIBUTION_SHIFT * width
        and 0 < len(text) <= ATTRIBUTION_MAX_CHARS
    ):
        return j
    return None


def _ends_with_colon(text: str) -> bool:
    return FOOTNOTE_REF.sub("", plain(text)).strip().endswith(":")


def verse_runs(
    lines: list[RawLine],
    *,
    right: float,
    width: float,
    spacing: float,
    is_body: Callable[[RawLine], bool],
    is_dialogue: Callable[[str], bool],
    ended: Callable[[int], bool] = lambda i: True,
) -> list[list[int]]:
    """Index runs of `lines` that are body-size poems (see module docstring).

    `ended(i)` says line i was ended on purpose, not wrapped. In ragged-right
    text every line stops short of the margin, so a poem's lines (all but
    its last) must also be ended on purpose.
    """

    def candidate(ln: RawLine) -> bool:
        text = plain(ln.text).strip()
        return (
            is_body(ln)
            and bool(text)
            and ln.x1 < right - FULL_LINE * width
            and not text.endswith("-")  # a word broken across lines: prose
            and not is_dialogue(text)
            and not is_scene_mark(text)
        )

    runs: list[list[int]] = []
    current: list[int] = []

    def close() -> None:
        # "ვიბეკე გრძნობს, რომ ეტირება:" after a poem introduces what follows
        # (dialogue, a quote); poems don't end on a colon.
        while current and _ends_with_colon(lines[current[-1]].text):
            current.pop()
        if len(current) >= MIN_LINES and all(ended(i) for i in current[:-1]):
            opens = sum(open_ending(lines[i].text) for i in current)
            if opens >= MIN_OPEN_ENDINGS * len(current):
                runs.append(list(current))

    for i, ln in enumerate(lines):
        if candidate(ln):
            if current:
                prev = lines[current[-1]]
                same_x = abs(ln.x0 - prev.x0) <= X_TOLERANCE
                near = ln.page != prev.page or ln.y0 - prev.y0 <= MAX_GAP * spacing
                if same_x and near and current[-1] == i - 1:
                    current.append(i)
                    continue
                close()
            current = [i]
        else:
            close()
            current = []
    close()
    return runs
