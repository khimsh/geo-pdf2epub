"""Move footnotes out of the page body and link them to their markers."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace

from .clean import body_font_size
from .hyphens import Dehyphenator
from .messages import note
from .models import (
    STYLE_CHARS,
    Footnote,
    Note,
    NoteKind,
    RawLine,
    footnote_ref,
    is_scene_mark,
    plain,
)

# Footnote text is at least this much smaller than the body text (points).
SMALLER_BY = 0.5

# A footnote's continuation on the next page has its type size and left
# margin, within these (points).
SAME_SIZE = 0.3
SAME_MARGIN = 3.0

# "9 სიმიტარი – ..." or "* სიმიტარი – ..." at the start of a footnote line.
# Books that mark footnotes with asterisks count them per page: *, **, ***.
_START = re.compile(r"\s*(\d{1,3}(?=\s)|\*{1,3})\s*(.*)", re.DOTALL)


def _without_label(text: str, label: str) -> str:
    """Footnote text without its leading number, keeping style markers."""
    return re.sub(
        rf"^((?:\s|[{STYLE_CHARS}])*){re.escape(label)}\s*", r"\1", text, count=1
    ).strip()


def _marker(label: str) -> re.Pattern[str]:
    """`label` glued to the end of a word or quote: "სიმიტარი9", "მთაზე“5", "მთაზე*".

    Style markers may follow it ("ფეხსაცმელი.1" at the end of an italic line).
    A label is whole: "*" isn't found in "მთაზე**".
    """
    return re.compile(
        rf"(?<=[^\s\d(\[–—*-]){re.escape(label)}(?=[{STYLE_CHARS}]*(?:[\s.,;:!?)»“”\"']|$))"
    )


def _continues(line: RawLine, previous: RawLine) -> bool:
    """`line` looks like the next line of the footnote ending with `previous`."""
    return (
        abs(line.font_size - previous.font_size) <= SAME_SIZE
        and abs(line.x0 - previous.x0) <= SAME_MARGIN
    )


def extract_footnotes(
    lines: list[RawLine],
) -> tuple[list[RawLine], list[Footnote], list[Note]]:
    """Find footnote blocks at page bottoms, link markers, drop them from the body.

    A footnote block is the run of small-font lines at the bottom of a page
    (after cleaning, so below the last body line). Each footnote starts with
    a number that also appears as a marker glued to a word in that page's
    body text, which is what tells it apart from small text that isn't a
    footnote (epigraphs, poems). The marker is replaced by `footnote_ref`.

    A footnote too long for its page goes on at the bottom of the next one,
    above that page's own footnotes and without a number. Such unnumbered
    lines join the previous page's last footnote when they have its type
    size and left margin.
    """
    if not lines:
        return [], [], []
    body_size = body_font_size(lines)
    dehyphenator = Dehyphenator.from_lines(line.text for line in lines)

    pages: dict[int, list[int]] = defaultdict(list)
    for i, line in enumerate(lines):
        pages[line.page].append(i)

    out = list(lines)
    drop: set[int] = set()
    footnotes: list[Footnote] = []
    notes: list[Note] = []
    # The last footnote of the previous page and its last line, if that
    # page ended with footnotes: where an unnumbered continuation belongs.
    last: tuple[int, RawLine] | None = None

    for page, idxs in sorted(pages.items()):
        idxs = sorted(idxs, key=lambda i: lines[i].y0)
        open_fn, last = last, None
        k = len(idxs)
        while k > 0 and lines[idxs[k - 1]].font_size < body_size - SMALLER_BY:
            k -= 1
        body, block = idxs[:k], idxs[k:]
        if not block or not body:
            continue

        def numbered(i: int) -> bool:
            if is_scene_mark(lines[i].text):  # "* * *", not a footnote
                return False
            m = _START.match(plain(lines[i].text))
            return m is not None and any(_marker(m.group(1)).search(out[b].text) for b in body)

        # Unnumbered lines before the page's own footnotes: the previous
        # page's last footnote, continued.
        lead = 0
        while lead < len(block) and not numbered(block[lead]):
            lead += 1
        if lead and open_fn and _continues(lines[block[0]], open_fn[1]):
            n, _ = open_fn
            text = footnotes[n].text
            for i in block[:lead]:
                text, _ = dehyphenator.join(text, lines[i].text.strip(), page)
            footnotes[n] = replace(footnotes[n], text=text)
            notes.append(
                note(
                    page,
                    NoteKind.FOOTNOTE,
                    "footnote.continued",
                    plain(lines[block[0]].text).strip()[:40],
                    label=footnotes[n].label,
                )
            )
            drop.update(block[:lead])
            last = (n, lines[block[lead - 1]])
            block = block[lead:]
            if not block:
                continue

        # Split the block into footnotes at lines starting with a label that
        # is also a marker in the body text.
        groups: list[tuple[str, list[str]]] = []
        for i in block:
            m = _START.match(plain(lines[i].text))
            if m and numbered(i):
                groups.append((m.group(1), [_without_label(lines[i].text, m.group(1))]))
            elif groups:
                groups[-1][1].append(lines[i].text.strip())
            else:
                break  # block doesn't start with a footnote: not footnotes
        else:
            for label, parts in groups:
                text = parts[0]
                for part in parts[1:]:
                    text, _ = dehyphenator.join(text, part, page)
                fn = Footnote(id=len(footnotes) + 1, label=label, text=text, page=page)
                footnotes.append(fn)
                pattern = _marker(label)
                b = next(b for b in body if pattern.search(out[b].text))
                out[b] = replace(
                    out[b], text=pattern.sub(footnote_ref(fn.id), out[b].text, count=1)
                )
            drop.update(block)
            last = (len(footnotes) - 1, lines[block[-1]])

    if footnotes:
        labels = ", ".join(fn.label for fn in footnotes[:5])
        notes.append(
            note(
                footnotes[0].page,
                NoteKind.FOOTNOTE,
                "footnote.linked",
                labels + (" …" if len(footnotes) > 5 else ""),
                n=len(footnotes),
            )
        )
    kept = [line for i, line in enumerate(out) if i not in drop]
    return kept, footnotes, notes
