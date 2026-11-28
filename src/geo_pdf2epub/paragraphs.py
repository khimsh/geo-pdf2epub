"""Join lines into paragraphs and undo line-break hyphenation (milestones 4-5)."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from statistics import median

from .models import Note, NoteKind, Paragraph, ParagraphKind, RawLine

# A line starting this far right of the left margin (points) is indented.
INDENT_MIN = 5.0
# Further right than this it's centered text, not a paragraph indent.
INDENT_MAX = 60.0
# A line ending further than this fraction of the text width short of the
# right margin is the last line of its paragraph.
SHORT_LINE = 0.1
# A vertical gap this many times the normal line spacing is a scene break.
SCENE_GAP = 1.5
# Font sizes this much larger than the body text are headings.
HEADING_SIZE = 1.5

_DIALOGUE = re.compile(r"[–—]")
_SCENE_MARK = re.compile(r"[*•·#~\s]+")
_HYPHENS = ("-", "­", "‐")


@dataclass(frozen=True, slots=True)
class Layout:
    """Typical page geometry of the book's body text."""

    left: float
    right: float
    spacing: float
    body_size: float

    @classmethod
    def of(cls, lines: list[RawLine]) -> Layout:
        weight: Counter[float] = Counter()
        for line in lines:
            weight[round(line.font_size, 1)] += len(line.text)
        body_size = weight.most_common(1)[0][0]
        body = [ln for ln in lines if abs(ln.font_size - body_size) < 0.5] or lines
        left = Counter(round(ln.x0) for ln in body).most_common(1)[0][0]
        x1s = sorted(ln.x1 for ln in body)
        right = x1s[int(len(x1s) * 0.9)]
        gaps = [
            b.y0 - a.y0
            for a, b in zip(body, body[1:])
            if a.page == b.page and b.y0 > a.y0
        ]
        spacing = median(gaps) if gaps else body_size * 1.4
        return cls(left=left, right=right, spacing=spacing, body_size=body_size)

    def indented(self, line: RawLine) -> bool:
        return INDENT_MIN < line.x0 - self.left <= INDENT_MAX

    def short(self, line: RawLine) -> bool:
        """Ends well before the right margin, so the paragraph ends here.

        A line ending in a hyphen continues on the next line however short
        it is (ragged-right text, or a long word wrapped early).
        """
        if line.text.rstrip().endswith(_HYPHENS):
            return False
        return line.x1 < self.right - SHORT_LINE * (self.right - self.left)

    def heading(self, line: RawLine) -> bool:
        return line.font_size >= self.body_size + HEADING_SIZE


def _join(text: str, line: str) -> str:
    # Keep the hyphen and drop the space for now; dehyphenation is milestone 5.
    if text.endswith(_HYPHENS):
        return text + line
    return f"{text} {line}"


def build_paragraphs(lines: list[RawLine]) -> tuple[list[Paragraph], list[Note]]:
    """Group consecutive lines into paragraphs.

    A new paragraph starts when the line is indented, starts with a dialogue
    dash, follows a short line, or changes font size. A large vertical gap
    or a line like "* * *" becomes a SCENE_BREAK; larger-than-body lines
    become HEADINGs. An unindented paragraph at the top of a page in a book
    that indents paragraphs may be a scene break hidden by the page break,
    so it gets a Note.

    TODO (milestone 5). When a line ends in "-" (or U+00AD / U+2010) and the
    next one starts with a Georgian letter, decide between joining and
    keeping the hyphen using word counts from the whole book, and record a
    Note(kind=NoteKind.HYPHEN, ...) for each decision.
    """
    lines = [line for line in lines if line.text.strip()]
    if not lines:
        return [], []
    layout = Layout.of(lines)
    uses_indent = sum(map(layout.indented, lines)) > 0.05 * len(lines)

    paras: list[Paragraph] = []
    notes: list[Note] = []
    prev: RawLine | None = None

    def scene_break(page: int) -> None:
        if paras and paras[-1].kind != ParagraphKind.SCENE_BREAK:
            paras.append(Paragraph(text="", page=page, kind=ParagraphKind.SCENE_BREAK))

    for line in lines:
        text = line.text.strip()
        kind = ParagraphKind.HEADING if layout.heading(line) else ParagraphKind.TEXT

        if _SCENE_MARK.fullmatch(text):
            scene_break(line.page)
            prev = None
            continue

        new_page = prev is not None and line.page != prev.page
        gap = (
            prev is not None
            and not new_page
            and line.y0 - prev.y0 > SCENE_GAP * layout.spacing
        )
        if gap and kind == ParagraphKind.TEXT and paras and paras[-1].kind == ParagraphKind.TEXT:
            scene_break(line.page)

        starts_new = (
            prev is None
            or gap
            or layout.indented(line)
            or _DIALOGUE.match(text) is not None
            or layout.short(prev)
            or abs(line.font_size - prev.font_size) >= 0.5
            or kind != paras[-1].kind
        )
        if starts_new:
            if (
                new_page
                and uses_indent
                and kind == ParagraphKind.TEXT
                and prev is not None
                and layout.short(prev)
                and not layout.indented(line)
                and not _DIALOGUE.match(text)
            ):
                notes.append(
                    Note(
                        page=line.page,
                        kind=NoteKind.OTHER,
                        context=text[:40],
                        decision="unindented paragraph at page top: possible scene break, kept as paragraph",
                    )
                )
            paras.append(Paragraph(text=text, page=line.page, kind=kind))
        else:
            paras[-1].text = _join(paras[-1].text, text)
        prev = line

    if paras and paras[-1].kind == ParagraphKind.SCENE_BREAK:
        paras.pop()
    return paras, notes
