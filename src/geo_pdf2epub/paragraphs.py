"""Join lines into paragraphs and undo line-break hyphenation (milestones 4-5)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from statistics import median

from .hyphens import HYPHENS, Dehyphenator
from .models import (
    Note,
    NoteKind,
    Paragraph,
    ParagraphKind,
    RawLine,
    is_chapter_text,
    is_scene_mark,
    plain,
)
from .quotes import quote_paragraphs
from .verse import attribution_after, verse_runs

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
# Chapter titles in bold or this much larger than the body (see chapter_titles).
TITLE_SIZE = 0.5
# Font sizes this much smaller are epigraphs and quotes (see quotes.py).
QUOTE_SIZE = 0.5

_DIALOGUE = re.compile(r"[–—]")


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
        if plain(line.text).rstrip().endswith(HYPHENS):
            return False
        return line.x1 < self.right - SHORT_LINE * (self.right - self.left)

    def heading(self, line: RawLine) -> bool:
        return line.font_size >= self.body_size + HEADING_SIZE

    def small(self, line: RawLine) -> bool:
        return line.font_size <= self.body_size - QUOTE_SIZE

    def raised(self, line: RawLine) -> bool:
        """Bold or a bit larger than the body, as modest chapter titles are."""
        return line.bold or line.font_size >= self.body_size + TITLE_SIZE


def chapter_titles(lines: list[RawLine], layout: Layout) -> set[int]:
    """Indexes of chapter titles set close to body size, and their subtitles.

    Large headings are found by size alone. A title like "თავი I" in bold
    or slightly larger type counts when it's short and opens a block (first
    on its page, or after a gap); a short raised line right under it is its
    subtitle ("ბოცვრის სოროში").
    """
    found: set[int] = set()
    for i, line in enumerate(lines):
        if layout.heading(line) or not layout.raised(line) or not layout.short(line):
            continue
        prev = lines[i - 1] if i else None
        opens_block = (
            prev is None
            or prev.page != line.page
            or line.y0 - prev.y0 > SCENE_GAP * layout.spacing
        )
        if is_chapter_text(line.text) and opens_block:
            found.add(i)
        elif (
            prev is not None
            and (i - 1) in found
            and prev.page == line.page
            and line.font_size >= layout.body_size + TITLE_SIZE
        ):
            found.add(i)
    return found


def build_paragraphs(
    lines: list[RawLine], chapter_lines: Collection[int] = ()
) -> tuple[list[Paragraph], list[Note]]:
    """Group consecutive lines into paragraphs.

    A new paragraph starts when the line is indented, follows a short line,
    or changes font size. In books that don't indent paragraphs, a line
    starting with a dialogue dash also starts one (in books that do, an
    unindented dash is a mid-paragraph "–" that wrapped to the line start).
    A large vertical gap or a line like "* * *" becomes a SCENE_BREAK;
    larger-than-body lines become HEADINGs, and a heading that wraps onto
    a second line stays one heading. Runs of smaller-than-body lines are
    epigraphs or quotes, split into QUOTE / VERSE / ATTRIBUTION by
    `quote_paragraphs`. An unindented paragraph at the top of a page in a book
    that indents paragraphs may be a scene break hidden by the page break,
    so it gets a Note.

    Lines are joined with a space, or across a hyphen by `Dehyphenator`,
    which uses word counts from the whole book. `chapter_lines` (indexes
    into `lines`, e.g. from bookmarks) are headings whatever they look like.
    """
    forced = {id(lines[i]) for i in chapter_lines}
    lines = [line for line in lines if line.text.strip()]
    if not lines:
        return [], []
    layout = Layout.of(lines)
    uses_indent = sum(map(layout.indented, lines)) > 0.05 * len(lines)
    dehyphenator = Dehyphenator.from_lines(line.text for line in lines)
    titles = chapter_titles(lines, layout) | {i for i, ln in enumerate(lines) if id(ln) in forced}
    title_lines = {id(lines[i]) for i in titles}

    paras: list[Paragraph] = []
    notes: list[Note] = []
    prev: RawLine | None = None

    # Poems in body-size type: line index -> poem number; and their sources.
    poem_of: dict[int, int] = {}
    sources: set[int] = set()
    for n, run in enumerate(
        verse_runs(
            lines,
            right=layout.right,
            width=layout.right - layout.left,
            spacing=layout.spacing,
            is_body=lambda ln: (
                not layout.small(ln) and not layout.heading(ln) and id(ln) not in title_lines
            ),
            is_dialogue=lambda t: _DIALOGUE.match(t) is not None,
        )
    ):
        for i in run:
            poem_of[i] = n
        source = attribution_after(
            lines, run, width=layout.right - layout.left, spacing=layout.spacing
        )
        if source is not None:
            sources.add(source)
        first = plain(lines[run[0]].text).strip()
        notes.append(
            Note(
                page=lines[run[0]].page,
                kind=NoteKind.VERSE,
                context=first[:40],
                decision=f"poem: {len(run)} lines kept as verse",
            )
        )

    def scene_break(line: RawLine) -> None:
        if paras and paras[-1].kind != ParagraphKind.SCENE_BREAK:
            paras.append(
                Paragraph(text="", page=line.page, kind=ParagraphKind.SCENE_BREAK, y0=line.y0)
            )

    quote: list[RawLine] = []
    for i, line in enumerate(lines):
        if i in sources:
            paras.append(
                Paragraph(
                    text=line.text.strip(),
                    page=line.page,
                    kind=ParagraphKind.ATTRIBUTION,
                    font_size=line.font_size,
                    y0=line.y0,
                )
            )
            prev = None
            continue
        if i in poem_of:
            text = line.text.strip()
            same_poem = i > 0 and poem_of.get(i - 1) == poem_of[i] and paras
            stanza_gap = (
                prev is not None
                and line.page == prev.page
                and line.y0 - prev.y0 > SCENE_GAP * layout.spacing
            )
            if same_poem and not stanza_gap:
                paras[-1].text += "\n" + text
            else:
                paras.append(
                    Paragraph(
                        text=text,
                        page=line.page,
                        kind=ParagraphKind.POEM,
                        font_size=line.font_size,
                        y0=line.y0,
                    )
                )
            prev = line
            continue
        if prev is not None and (i - 1) in poem_of:
            prev = None  # the line after a poem starts a paragraph
        if layout.small(line):
            quote.append(line)
            continue
        if quote:
            paras.extend(quote_paragraphs(quote, dehyphenator, layout.right))
            quote, prev = [], None  # the next body line starts a paragraph

        text = line.text.strip()
        bare = plain(text)  # for matching; `text` keeps the style markers
        heading = layout.heading(line) or i in titles
        kind = ParagraphKind.HEADING if heading else ParagraphKind.TEXT

        if is_scene_mark(bare):
            scene_break(line)
            prev = None
            continue

        new_page = prev is not None and line.page != prev.page
        gap = (
            prev is not None
            and not new_page
            and line.y0 - prev.y0 > SCENE_GAP * layout.spacing
        )
        if gap and kind == ParagraphKind.TEXT and paras and paras[-1].kind == ParagraphKind.TEXT:
            scene_break(line)

        heading_continues = (
            kind == ParagraphKind.HEADING
            and prev is not None
            and paras[-1].kind == ParagraphKind.HEADING
            and not is_chapter_text(paras[-1].text)  # "თავი I", then its subtitle
            and not new_page
            and abs(line.font_size - prev.font_size) < 0.5
            and line.y0 - prev.y0 <= 2 * line.font_size
        )
        starts_new = not heading_continues and (
            prev is None
            or gap
            or layout.indented(line)
            or (not uses_indent and _DIALOGUE.match(bare) is not None)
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
                and not _DIALOGUE.match(bare)
            ):
                notes.append(
                    Note(
                        page=line.page,
                        kind=NoteKind.OTHER,
                        context=bare[:40],
                        decision="unindented paragraph at page top: possible scene break, kept as paragraph",
                    )
                )
            paras.append(
                Paragraph(
                    text=text, page=line.page, kind=kind, font_size=line.font_size, y0=line.y0
                )
            )
        else:
            paras[-1].text, note = dehyphenator.join(paras[-1].text, text, line.page)
            if note:
                notes.append(note)
        prev = line
    paras.extend(quote_paragraphs(quote, dehyphenator, layout.right))

    if paras and paras[-1].kind == ParagraphKind.SCENE_BREAK:
        paras.pop()
    if summary := dehyphenator.summary():
        notes.append(summary)
    return paras, notes
