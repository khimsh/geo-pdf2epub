"""Notes -> human-readable report text, in Georgian or English."""

from __future__ import annotations

from .messages import KIND_NAMES, NO_NOTES, PAGE, Lang, context, decision
from .models import Note


def format_report(notes: list[Note], lang: Lang = "ka") -> str:
    """One line per note: page, kind, the text it's about, what was decided."""
    if not notes:
        return NO_NOTES[lang] + "\n"
    rows = sorted(notes, key=lambda n: (n.page, n.kind))
    kinds = KIND_NAMES[lang]
    width = max(len(kinds[n.kind]) for n in rows)
    arrow = "->" if lang == "en" else "→"
    lines = [
        f"{PAGE[lang]}{n.page + 1:<4} {kinds[n.kind]:<{width}}  "
        f"{context(n, lang)!r} {arrow} {decision(n, lang)}"
        for n in rows
    ]
    return "\n".join(lines) + "\n"
