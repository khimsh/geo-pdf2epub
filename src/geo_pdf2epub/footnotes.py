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
# "6საიენტოლოგიის ...": without the space, only for a marker printed raised.
_GLUED_START = re.compile(r"\s*(\d{1,3})(?=[^\W\d_]|[(„“\"«])")

# Case endings and postpositions, which may follow a marker without a hyphen.
_ENDINGS = frozenset("ს ის მა მ ით ად დ ში ზე თან თვის დან იდან ისა ისთვის ები ების ებს".split())
# An ending printed apart from its word, "schadenfreude5 ს": only those that
# aren't words themselves ("ის" is), nor an initial ("ს. ჩიტაძე").
_LOOSE_ENDING = re.compile(rf"([{STYLE_CHARS}]*) +(?=(?:ს|მ|ით|ად|ში|ზე|დან|იდან)(?![\w.]))")
_LETTERS = re.compile(r"[^\W\d_]+")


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


def _raised_marker(label: str) -> re.Pattern[str]:
    """`label` with any spacing, for a number the PDF prints raised: "გამო 3",
    "სულიც7მამამისს"."""
    # Not the number inside a footnote_ref already put on the line.
    return re.compile(rf"(?<!\d)(?<!{footnote_ref(0)[0]}){re.escape(label)}(?!\d)")


def _find_marker(line: RawLine, label: str) -> re.Match[str] | None:
    """Where `line` has the marker `label`, if it does.

    When a raised number is on the line more than once, the one glued to a
    word is the marker.
    """
    if m := _marker(label).search(line.text):
        return m
    if label not in line.raised:
        return None
    found = list(_raised_marker(label).finditer(line.text))
    glued = [m for m in found if m.start() and not line.text[m.start() - 1].isspace()]
    return next(iter(glued or found), None)


def _link(text: str, m: re.Match[str], footnote_id: int) -> str:
    """Put the footnote's token in place of its marker `m`.

    The marker belongs to the word before it, so a space between them goes.
    A word stuck to its end ("სულიც7მამამისს") gets its space back; a case
    ending ("schadenfreude5ს") stays, but none can follow a full stop. An
    ending printed apart ("schadenfreude5 ს") is joined with a hyphen.
    """
    before, after = text[: m.start()].rstrip(), text[m.end() :]
    if plain(before)[-1:].isalpha():
        after = _LOOSE_ENDING.sub(r"\1-", after, count=1) if _LOOSE_ENDING.match(after) else after
    word = _LETTERS.match(after)
    ending = word and word.group() in _ENDINGS and plain(before)[-1:].isalpha()
    space = " " if word and not ending else ""
    return f"{before}{footnote_ref(footnote_id)}{space}{after}"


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

        def label_of(i: int) -> str | None:
            """The label line `i` starts with, if the page's text has its marker."""
            text = plain(lines[i].text)
            if is_scene_mark(text):  # "* * *", not a footnote
                return None
            if m := _START.match(text):
                label = m.group(1)
                return label if any(_find_marker(out[b], label) for b in body) else None
            if m := _GLUED_START.match(text):
                label = m.group(1)
                return label if any(label in out[b].raised for b in body) else None
            return None

        # Unnumbered lines before the page's own footnotes: the previous
        # page's last footnote, continued.
        lead = 0
        while lead < len(block) and label_of(block[lead]) is None:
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
            own = label_of(i)
            if own is not None:
                groups.append((own, [_without_label(lines[i].text, own)]))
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
                for b in body:
                    if m := _find_marker(out[b], label):
                        out[b] = replace(out[b], text=_link(out[b].text, m, fn.id))
                        break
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
