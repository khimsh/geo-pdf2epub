"""Move footnotes out of the page body and link them to their markers."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace

from .clean import body_font_size
from .hyphens import Dehyphenator
from .models import STYLE_CHARS, Footnote, Note, NoteKind, RawLine, footnote_ref, plain

# Footnote text is at least this much smaller than the body text (points).
SMALLER_BY = 0.5

# "9 სიმიტარი – ..." at the start of a footnote line.
_START = re.compile(r"\s*(\d{1,3})\s+(.*)", re.DOTALL)


def _without_label(text: str, label: str) -> str:
    """Footnote text without its leading number, keeping style markers."""
    return re.sub(rf"^((?:\s|[{STYLE_CHARS}])*){label}\s*", r"\1", text, count=1).strip()


def _marker(label: str) -> re.Pattern[str]:
    """`label` glued to the end of a word or quote: "სიმიტარი9", "მთაზე“5".

    Style markers may follow it ("ფეხსაცმელი.1" at the end of an italic line).
    """
    return re.compile(
        rf"(?<=[^\s\d(\[–—-]){label}(?=[{STYLE_CHARS}]*(?:[\s.,;:!?)»“”\"']|$))"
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

    for page, idxs in pages.items():
        idxs = sorted(idxs, key=lambda i: lines[i].y0)
        k = len(idxs)
        while k > 0 and lines[idxs[k - 1]].font_size < body_size - SMALLER_BY:
            k -= 1
        body, block = idxs[:k], idxs[k:]
        if not block or not body:
            continue

        # Split the block into footnotes at lines starting with a label that
        # is also a marker in the body text.
        groups: list[tuple[str, list[str]]] = []
        for i in block:
            m = _START.match(plain(lines[i].text))
            if m and any(_marker(m.group(1)).search(out[b].text) for b in body):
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

    if footnotes:
        labels = ", ".join(fn.label for fn in footnotes[:5])
        notes.append(
            Note(
                page=footnotes[0].page,
                kind=NoteKind.FOOTNOTE,
                context=labels + (" …" if len(footnotes) > 5 else ""),
                decision=f"linked {len(footnotes)} footnotes to their markers",
            )
        )
    kept = [line for i, line in enumerate(out) if i not in drop]
    return kept, footnotes, notes
