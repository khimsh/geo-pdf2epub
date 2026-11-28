"""Notes -> human-readable report text."""

from __future__ import annotations

from .models import Note


def format_report(notes: list[Note]) -> str:
    if not notes:
        return "No uncertain decisions.\n"
    rows = sorted(notes, key=lambda n: (n.page, n.kind))
    width = max(len(n.kind) for n in rows)
    lines = [
        f"p.{n.page + 1:<4} {n.kind:<{width}}  {n.context!r} -> {n.decision}"
        for n in rows
    ]
    return "\n".join(lines) + "\n"
