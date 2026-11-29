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
# Justified text: of the lines ending in the right quarter of the width, at
# least this share end at the margin (justified books measure 0.86-0.98,
# ragged-right text about 0.25).
JUSTIFIED = 0.6
# Spacing between paragraphs: a gap this many line spacings or more that
# at least this share of line gaps have (one per paragraph). Books without
# it have well under 3% such gaps (chapter starts, stanzas, scene breaks).
PARAGRAPH_GAP_MIN = 1.15
PARAGRAPH_GAP_SHARE = 0.05
PARAGRAPH_GAP_COUNT = 10  # and at least this many
# Chapter titles in bold or this much larger than the body (see chapter_titles).
TITLE_SIZE = 0.5
# Font sizes this much smaller are epigraphs and quotes (see quotes.py).
QUOTE_SIZE = 0.5

_DIALOGUE = re.compile(r"[–—]")
# A paragraph indent typed as spaces (or a tab) at the start of the line.
_SPACE_INDENT = re.compile(r"(?:\s{2,}|\t)\S")
# A line ending a sentence, or introducing what follows (a song, a letter).
_SENTENCE_END = re.compile(r"[.!?…»“”\")]\W*$")
_INTRO_END = re.compile(r":\W*$")


@dataclass(frozen=True, slots=True)
class Layout:
    """Typical page geometry of the book's body text."""

    left: float
    right: float
    spacing: float
    body_size: float
    justified: bool = True
    edge: float = 0.0  # where the longest lines end (ragged text); 0: `right`
    paragraph_gap: float | None = None  # extra space between paragraphs, if any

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
        width = right - left
        edge = x1s[int(len(x1s) * 0.98)]
        near = [x for x in x1s if x >= edge - 0.25 * width]
        justified = sum(x >= edge - 0.02 * width for x in near) >= JUSTIFIED * len(near)
        wide = Counter(
            round(g / spacing, 1) for g in gaps if PARAGRAPH_GAP_MIN * spacing <= g < 3 * spacing
        )
        paragraph_gap = None
        count = sum(wide.values())
        if count >= max(PARAGRAPH_GAP_COUNT, PARAGRAPH_GAP_SHARE * len(gaps)):
            paragraph_gap = wide.most_common(1)[0][0] * spacing
        return cls(
            left=left,
            right=right,
            spacing=spacing,
            body_size=body_size,
            justified=justified,
            edge=edge,
            paragraph_gap=paragraph_gap,
        )

    @property
    def scene_gap(self) -> float:
        """A gap above this (from line top to line top) is a scene break."""
        if self.paragraph_gap is None:
            return SCENE_GAP * self.spacing
        return self.paragraph_gap + 0.75 * self.spacing

    def paragraph_break(self, prev: RawLine, line: RawLine) -> bool:
        """`prev` ends its paragraph, judged by where it ends.

        Justified text: it stops short of the right margin. Ragged-right
        text, where every line stops short somewhere: the next line's first
        word would have fit after it, so the line was ended on purpose, not
        wrapped. Word widths are estimated from `prev`'s average letter
        width, so the word must fit with a letter to spare. A line ending
        in a hyphen always continues.
        """
        if plain(prev.text).rstrip().endswith(HYPHENS):
            return False
        if self.justified:
            return self.short(prev)
        prev_text = plain(prev.text).strip()
        words = plain(line.text).split()
        if not prev_text or not words:
            return False
        # Spaces and punctuation are narrower than letters: count them half.
        narrow = sum(1 for c in prev_text if not c.isalnum())
        letter = prev.width / (len(prev_text) - narrow / 2)
        room = (self.edge or self.right) - prev.x1
        return (len(words[0]) + 1) * letter <= room - letter  # a letter to spare

    def indented(self, line: RawLine) -> bool:
        """Starts a little right of the margin, or with typed spaces.

        Some Word files indent paragraphs with spaces instead of a first-line
        indent: the line's box starts at the margin, its text with spaces.
        """
        if _SPACE_INDENT.match(plain(line.text)):
            return True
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
            ended=lambda i: (
                layout.justified
                or (i + 1 < len(lines) and layout.paragraph_break(lines[i], lines[i + 1]))
            ),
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
        step = line.y0 - prev.y0 if prev is not None and not new_page else 0.0
        # A wide gap starts a paragraph, and is a scene break after a sentence.
        # After a colon ("ეს სიმღერა დაიწყო:") it sets off what follows; in
        # mid-sentence it's a layout glitch and means nothing.
        ending = plain(prev.text) if prev is not None else ""
        wide = step > layout.scene_gap
        scene = wide and _SENTENCE_END.search(ending) is not None
        gap = scene or (wide and _INTRO_END.search(ending) is not None)
        spaced = (  # the extra space some books put between paragraphs
            layout.paragraph_gap is not None and step >= layout.paragraph_gap - 0.25 * layout.spacing
        )
        if scene and kind == ParagraphKind.TEXT and paras and paras[-1].kind == ParagraphKind.TEXT:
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
            or spaced
            or layout.indented(line)
            or (not uses_indent and _DIALOGUE.match(bare) is not None)
            # Ragged text with indents: the indent marks paragraphs; line ends,
            # which only estimate word widths, would only add false breaks.
            or ((layout.justified or not uses_indent) and layout.paragraph_break(prev, line))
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
    if not layout.justified and not uses_indent and layout.paragraph_gap is None and paras:
        notes.append(
            Note(
                page=paras[0].page,
                kind=NoteKind.OTHER,
                context="ragged-right text, no indents",
                decision="paragraph breaks read from line ends; a paragraph whose last line "
                "is nearly full runs into the next one: check long paragraphs",
            )
        )
    if summary := dehyphenator.summary():
        notes.append(summary)
    return paras, notes
