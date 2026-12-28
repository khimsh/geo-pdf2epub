"""Join lines into paragraphs and undo line-break hyphenation (milestones 4-5)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass, replace
from statistics import median

from . import plays
from .hyphens import HYPHENS, Dehyphenator
from .messages import note
from .models import (
    BOLD_OFF,
    BOLD_ON,
    FORMULA,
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
# A centered line sits at least this fraction of the text width clear of
# each margin (see Layout.centered).
CENTERED_INSET = 0.15
# Large type this long (in words) is an epigraph, not a title (see
# large_epigraphs); attribution lines under it, at most this many.
EPIGRAPH_MIN_WORDS = 15
ATTRIBUTION_MAX_LINES = 4
# Font sizes this much smaller are epigraphs and quotes (see quotes.py).
QUOTE_SIZE = 0.5

_DIALOGUE = re.compile(r"[–—]")
# A paragraph indent typed as spaces (or a tab) at the start of the line.
_SPACE_INDENT = re.compile(r"(?:\s{2,}|\t)\S")
# A line ending a sentence, or introducing what follows (a song, a letter).
_SENTENCE_END = re.compile(r"[.!?…»“”\")]\W*$")
_INTRO_END = re.compile(r":\W*$")
# A line stopping in mid-sentence: on a word or a comma.
_MID_SENTENCE = re.compile(r"(?:[^\W_]|,)$")
# A line ending in a broken word, and one that can go on with it.
_BROKEN_WORD = re.compile(r"[ა-ჰ][-\u00ad‐]$")
_WORD_START = re.compile(r"[ა-ჰ]{2}|[ა-ჰ](?![.)])")
# An exercise's number, its text set in from it: "7.12. 1) იპოვეთ".
# An exercise's bold number, "4.47."; and an item's, "2)".
_EXERCISE = re.compile(rf"{BOLD_ON}\d{{1,3}}\.\d{{1,3}}\.{BOLD_OFF}")
_ITEM = re.compile(r"\d{1,2}\)\s")
_NUMBERED = re.compile(r"\W*\d{1,3}\s*[.)]")
# A figure's number under it, or beside the text: "ნახ. 25".
_CAPTION = re.compile(r"(?:ნახ|სურ)\.?\s*\d+\W*")
# A line that opens a speech or a quote: a dash, "_" typed for one, a quote mark.
_SPEECH_START = re.compile(r"[–—‒_\-„«\"“]")
# A line this share of the text width or longer that stops in mid-sentence
# was broken by hand, not ended (see Layout.broken_mid_sentence).
MID_SENTENCE_WIDTH = 0.4
# A line ending within this many points of the right margin reaches it.
AT_MARGIN = 1.0
# A title run into the first line of its text is at most this much larger.
RUN_IN_SIZE = 1.5
# A book with this many short lines stopping in mid-sentence, and this share
# of all its short lines, was typed with hard line breaks (Shantaram: 99,
# 1.3%). With fewer, such a line ends a paragraph whose full stop is missing,
# or a chapter subtitle (Nicholas Nickleby: 22, 0.3%), and stays an end.
HARD_BREAKS_MIN = 10
HARD_BREAKS_SHARE = 0.007
# "თავი" and a numeral: an ordinal ("პირველი", "მეორე", "ოცდამეერთე",
# "მეორმოცე"), a number or a Roman numeral, maybe with a full stop.
_NUMBERED_CHAPTER = re.compile(
    r"თავი\s+(?:პირველი|(?:[ა-ჰ]+და)?მე[ა-ჰ]+ე|\d{1,3}|[IVXLC]+)\.?"
)


# A gap size shared by this share of line gaps is a candidate line spacing.
SPACING_SHARE = 0.1


def _line_spacing(gaps: list[float]) -> float:
    """Normal line spacing: the smallest gap that many lines share.

    Usually the median, but in a play of one-line speeches separated by
    extra space, the space between speeches is the most common gap.
    """
    sizes = Counter(round(g) for g in gaps)
    frequent = [size for size, n in sizes.items() if n >= SPACING_SHARE * len(gaps)]
    if not frequent:
        return median(gaps)
    smallest = min(frequent)
    return median(g for g in gaps if abs(g - smallest) <= 1)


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
    indent: float | None = None  # the usual paragraph indent, if the book indents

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
        spacing = _line_spacing(gaps) if gaps else body_size * 1.4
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
        indents = Counter(
            round(ln.x0 - left) for ln in body if INDENT_MIN < ln.x0 - left <= INDENT_MAX
        )
        indent = float(indents.most_common(1)[0][0]) if indents else None
        return cls(
            left=left,
            right=right,
            spacing=spacing,
            body_size=body_size,
            justified=justified,
            edge=edge,
            paragraph_gap=paragraph_gap,
            indent=indent,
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
        return self.word_fits(prev, line)

    def word_fits(self, prev: RawLine, line: RawLine) -> bool:
        """The next line's first word would have fit after `prev`, with a
        letter to spare: `prev` was ended on purpose, not wrapped."""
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

    def broken_mid_sentence(self, prev: RawLine, line: RawLine) -> bool:
        """`prev` stops in mid-sentence, so `line` carries the sentence on,
        however it looks.

        Some PDFs hold hard line breaks typed in the middle of a sentence
        (Shantaram: "...ციხიდან გამოქცეულს" on a short line, the rest
        indented below it), or lines shifted a little right that look
        indented (Akutagawa, at an indent no paragraph uses). A line that
        ends on a word or a comma and is too long to be a greeting, a
        signature or a title ("ძვირფასო ჯონ,") goes on, unless the next
        line opens a speech or a quote.

        Two short lines in a row are verse, not a broken sentence: one of
        the two must reach the right margin. A long line must reach it
        exactly, as a justified line does: verse, and a paragraph whose
        full stop is missing, stop a little short. And the line after a
        long one must not start at the usual paragraph indent: there it's a
        real new paragraph after a missing full stop (a subtitle, a draft
        broken off on purpose). The caller decides on a short `prev`: it
        goes on only in a book typed with hard line breaks, and not when
        it is a whole paragraph by itself, as a greeting is.
        """
        prev_text = plain(prev.text).rstrip()
        if not _MID_SENTENCE.search(prev_text) or prev_text.endswith(HYPHENS):
            return False
        if _SPEECH_START.match(plain(line.text).lstrip()):
            return False
        if self.centered(prev) or abs(line.font_size - prev.font_size) >= 0.5:
            return False
        if self.short(prev):
            if self.short(line):
                return False
        elif prev.x1 < self.right - AT_MARGIN or self.usual_indent(line):
            return False
        return prev.width >= MID_SENTENCE_WIDTH * (self.right - self.left)

    def runs_on(self, prev: RawLine, line: RawLine, opened: bool, hanging: bool = False) -> bool:
        """`line` carries on `prev`'s word or sentence, whatever the space
        between them: a line with a fraction or a tall sign stands further off.

        `prev` ends in a broken word, or it fills the line without ending a
        sentence and `line` starts at the margin, or both start at the same
        indent and `prev` isn't its paragraph's first line (`opened`). In the
        text of an exercise, set in from its number (`hanging`), every full
        line goes on.
        """
        before, after = plain(prev.text).rstrip(), plain(line.text).lstrip()
        if not _WORD_START.match(after):
            return False
        larger = prev.font_size - line.font_size  # a title may open the line in larger type
        if larger <= -0.5 or larger > RUN_IN_SIZE:
            return False
        if larger < 0.5 and _BROKEN_WORD.search(before):
            return True
        if before.endswith(",") and self.short(line):
            return False  # a greeting and its signature, or verse
        if not self.justified or prev.x1 < self.right - INDENT_MIN:
            return False
        if hanging and larger < 0.5:
            return True
        if not (_MID_SENTENCE.search(before) or FORMULA.match(before[-1:])):
            return False
        if abs(line.x0 - self.left) <= INDENT_MIN:
            return True
        return larger < 0.5 and not opened and abs(line.x0 - prev.x0) <= AT_MARGIN

    def under_number(self, prev: RawLine, line: RawLine) -> bool:
        """`line` is set in from the exercise number that opens `prev`."""
        return (
            abs(prev.x0 - self.left) <= INDENT_MIN and self.indented(line)
            and _NUMBERED.match(plain(prev.text)) is not None
        )

    def usual_indent(self, line: RawLine) -> bool:
        """Starts at the book's usual paragraph indent (within 2 points)."""
        return self.indent is not None and abs(line.x0 - self.left - self.indent) <= 2

    def heading(self, line: RawLine) -> bool:
        return line.font_size >= self.body_size + HEADING_SIZE

    def small(self, line: RawLine) -> bool:
        return line.font_size <= self.body_size - QUOTE_SIZE

    def raised(self, line: RawLine) -> bool:
        """Bold or a bit larger than the body, as modest chapter titles are."""
        return line.bold or line.font_size >= self.body_size + TITLE_SIZE

    def centered(self, line: RawLine) -> bool:
        """Set in the middle of the line, well clear of both margins.

        Word files often center from the paragraph indent, not the margin,
        so the two insets may differ by up to an indent.
        """
        width = self.right - self.left
        before, after = line.x0 - self.left, self.right - line.x1
        return (
            min(before, after) >= CENTERED_INSET * width
            and abs(before - after) <= INDENT_MAX
        )


# Odd and even pages whose margins differ by more than this are mirrored.
MIRROR_MIN = 2.0
MIRROR_LINES = 20  # body lines needed on each side to tell


def align_mirrored_margins(lines: list[RawLine]) -> list[RawLine]:
    """Lines with odd pages shifted onto the even pages' margins.

    Books printed for binding have mirrored margins: the text block sits
    further right on odd pages. Without aligning, every line on one side
    looks indented. The shift is the difference of the most common line
    start on odd and on even pages, and the right edge must move as much:
    the whole text block shifts, not just where lines start.
    """
    if not lines:
        return lines
    body = round(Counter(round(ln.font_size, 1) for ln in lines).most_common(1)[0][0], 1)
    sides: dict[int, list[RawLine]] = {0: [], 1: []}
    for ln in lines:
        if abs(ln.font_size - body) < 0.5:
            sides[ln.page % 2].append(ln)
    if min(len(sides[0]), len(sides[1])) < MIRROR_LINES:
        return lines

    def start(side: list[RawLine]) -> float:
        common = Counter(round(ln.x0) for ln in side).most_common(1)[0][0]
        return median(ln.x0 for ln in side if abs(ln.x0 - common) <= 1)

    def edge(side: list[RawLine]) -> float:
        return sorted(ln.x1 for ln in side)[int(len(side) * 0.9)]

    shift = start(sides[0]) - start(sides[1])
    if abs(shift) <= MIRROR_MIN or abs(shift - (edge(sides[0]) - edge(sides[1]))) > MIRROR_MIN:
        return lines
    return [
        replace(ln, x0=ln.x0 + shift, x1=ln.x1 + shift) if ln.page % 2 else ln for ln in lines
    ]


def chapter_titles(lines: list[RawLine], layout: Layout) -> set[int]:
    """Indexes of chapter titles set close to body size, and their subtitles.

    Large headings are found by size alone. A title like "თავი I" in bold
    or slightly larger type counts when it's short and opens a block (first
    on its page, or after a gap); a short raised line right under it is its
    subtitle ("ბოცვრის სოროში").

    Some books set titles in plain body type ("თავი მეორე" in Nicholas
    Nickleby). A line that is only "თავი" and a numeral ("თავი მეორე",
    "თავი ოცდამეერთე", "თავი 2", "თავი II") counts wherever it stands, as
    long as it is a line of its own: first on its page, or after a line
    that ended its paragraph. A centered line right under it is its
    subtitle.
    """
    found: set[int] = set()
    plain_titles: set[int] = set()
    for i, line in enumerate(lines):
        if layout.heading(line) or not layout.short(line):
            continue
        prev = lines[i - 1] if i else None
        first_on_page = prev is None or prev.page != line.page
        under_title = prev is not None and (i - 1) in found and prev.page == line.page
        if not layout.raised(line):
            stands_alone = first_on_page or (
                prev is not None
                and (
                    layout.short(prev)
                    or line.y0 - prev.y0 > SCENE_GAP * layout.spacing
                )
            )
            if stands_alone and _NUMBERED_CHAPTER.fullmatch(plain(line.text).strip()):
                found.add(i)
                plain_titles.add(i)
            elif under_title and (i - 1) in plain_titles and layout.centered(line):
                found.add(i)
            continue
        opens_block = first_on_page or (
            prev is not None and line.y0 - prev.y0 > SCENE_GAP * layout.spacing
        )
        if is_chapter_text(line.text) and opens_block:
            found.add(i)
        elif under_title and line.font_size >= layout.body_size + TITLE_SIZE:
            found.add(i)
    return found


def large_epigraphs(lines: list[RawLine], layout: Layout) -> tuple[set[int], set[int]]:
    """Indexes of epigraph lines set in large type, and of their attributions.

    Some books set an epigraph bigger than the text, on a page of its own
    (Correspondent: a Joan Didion passage in 14pt). By size it would be a
    heading; a run of heading-size lines on one page that holds a whole
    sentence of `EPIGRAPH_MIN_WORDS` words or more is a quote instead.
    The short lines under it on the same page are its source: all of them
    when they end the page (up to `ATTRIBUTION_MAX_LINES`), else those
    that are centered.
    """
    quote: set[int] = set()
    sources: set[int] = set()
    i = 0
    while i < len(lines):
        if not layout.heading(lines[i]):
            i += 1
            continue
        j = i
        while (
            j + 1 < len(lines)
            and lines[j + 1].page == lines[i].page
            and abs(lines[j + 1].font_size - lines[i].font_size) < 0.5
        ):
            j += 1
        text = " ".join(plain(ln.text) for ln in lines[i : j + 1])
        if len(text.split()) >= EPIGRAPH_MIN_WORDS and _SENTENCE_END.search(text):
            quote.update(range(i, j + 1))
            rest = []
            k = j + 1
            while k < len(lines) and lines[k].page == lines[i].page:
                rest.append(k)
                k += 1
            if all(not layout.heading(lines[n]) and layout.short(lines[n]) for n in rest) and (
                len(rest) <= ATTRIBUTION_MAX_LINES
            ):
                sources.update(rest)
            else:
                for n in rest:
                    if layout.heading(lines[n]) or not layout.short(lines[n]):
                        break
                    if not layout.centered(lines[n]):
                        break
                    sources.add(n)
        i = j + 1
    return quote, sources


def build_paragraphs(
    lines: list[RawLine], chapter_lines: Collection[int] = (), whole_titles: bool = False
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
    into `lines`, e.g. from bookmarks) are headings whatever they look like; with
    `whole_titles` each is a complete title, joined with nothing.
    """
    keep = [i for i, line in enumerate(lines) if line.text.strip()]
    wanted = set(chapter_lines)
    forced = {k for k, i in enumerate(keep) if i in wanted}  # indexes after filtering
    lines = align_mirrored_margins([lines[i] for i in keep])
    if not lines:
        return [], []
    layout = Layout.of(lines)
    uses_indent = sum(map(layout.indented, lines)) > 0.05 * len(lines)
    dehyphenator = Dehyphenator.from_lines(line.text for line in lines)
    titles = chapter_titles(lines, layout) | forced

    play = plays.detect(
        lines,
        ended=lambda i: i + 1 >= len(lines) or plays.new_paragraph(lines[i], lines[i + 1], layout),
    )
    if play is not None:
        headings = titles | {i for i, ln in enumerate(lines) if layout.heading(ln)}
        speeches, play_notes = plays.build(lines, layout, play, dehyphenator, headings)
        if summary := dehyphenator.summary():
            play_notes.append(summary)
        return speeches, play_notes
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
            note(lines[run[0]].page, NoteKind.VERSE, "verse.poem", first[:40], n=len(run))
        )

    # Short lines broken in mid-sentence, inside paragraphs (not indented,
    # the line before long: not a greeting) and outside poems. Enough of
    # them, and the book was typed with hard line breaks: there a short line
    # stopping in mid-sentence doesn't end its paragraph.
    hard_breaks = sum(
        1
        for i in range(1, len(lines) - 1)
        if i not in poem_of
        and layout.short(lines[i])
        and not layout.indented(lines[i])
        and not layout.short(lines[i - 1])
        and lines[i].page == lines[i + 1].page
        and layout.broken_mid_sentence(lines[i], lines[i + 1])
    )
    short_lines = sum(map(layout.short, lines))
    short_breaks = hard_breaks >= max(HARD_BREAKS_MIN, HARD_BREAKS_SHARE * short_lines)

    big_quote, big_sources = large_epigraphs(lines, layout)
    sources |= big_sources

    def scene_break(line: RawLine) -> None:
        if paras and paras[-1].kind != ParagraphKind.SCENE_BREAK:
            paras.append(
                Paragraph(text="", page=line.page, kind=ParagraphKind.SCENE_BREAK, y0=line.y0)
            )

    quote: list[RawLine] = []
    opened = True  # `prev` started its paragraph
    first_x0 = 0.0  # where its first line starts
    hanging = False  # in the text of an exercise, set in from its number
    captions: list[Paragraph] = []  # waiting for the paragraph they stand beside to end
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
        if i in big_quote:
            # One passage, centered: its ragged edges aren't paragraph breaks.
            if i - 1 in big_quote and paras and paras[-1].kind == ParagraphKind.QUOTE:
                paras[-1].text, _ = dehyphenator.join(paras[-1].text, line.text.strip(), line.page)
            else:
                paras.append(
                    Paragraph(
                        text=line.text.strip(),
                        page=line.page,
                        kind=ParagraphKind.QUOTE,
                        font_size=line.font_size,
                        y0=line.y0,
                    )
                )
            prev = None
            continue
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

        if _CAPTION.fullmatch(bare) and prev is not None and kind == ParagraphKind.TEXT:
            if not _SENTENCE_END.search(plain(prev.text)) and paras[-1].kind == ParagraphKind.TEXT:
                captions.append(Paragraph(text, line.page, kind, font_size=line.font_size, y0=line.y0))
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
            and not is_chapter_text(bare)  # a title, then "მოქმედება პირველი"
            and not new_page
            and abs(line.font_size - prev.font_size) < 0.5
            and line.y0 - prev.y0 <= 2 * line.font_size
            and not (whole_titles and (i in forced or i - 1 in forced))
        )
        carries_on = (
            kind == ParagraphKind.TEXT
            and prev is not None
            and not wide
            and paras[-1].kind == ParagraphKind.TEXT
            and layout.broken_mid_sentence(prev, line)
            and not (layout.short(prev) and (opened or not short_breaks))
        )
        hanging = prev is not None and (
            layout.under_number(prev, line) or (hanging and abs(line.x0 - prev.x0) <= AT_MARGIN)
        )
        carries_on = carries_on or (
            kind == ParagraphKind.TEXT
            and prev is not None
            and paras[-1].kind == ParagraphKind.TEXT
            and layout.runs_on(prev, line, opened, hanging)
        )
        starts_new = not heading_continues and not carries_on and (
            prev is None
            or _EXERCISE.match(text) is not None
            # A dictionary's next word, in bold where the last one started.
            or (
                text.startswith(BOLD_ON) and paras[-1].text.startswith(BOLD_ON)
                and abs(line.x0 - first_x0) <= AT_MARGIN and _SENTENCE_END.search(ending) is not None
            )
            or gap
            or spaced
            or layout.indented(line)
            # Dialogue; but not on a line set in deeper than its paragraph's
            # first, as under a dictionary's word.
            or (not uses_indent and _DIALOGUE.match(bare) is not None and line.x0 - first_x0 <= INDENT_MIN)
            # Ragged text with indents: the indent marks paragraphs; line ends,
            # which only estimate word widths, would only add false breaks.
            or ((layout.justified or not uses_indent) and layout.paragraph_break(prev, line))
            or abs(line.font_size - prev.font_size) >= 0.5
            or kind != paras[-1].kind
        )
        opened = starts_new
        if starts_new:
            first_x0 = line.x0
        if starts_new:
            paras += captions
            captions = []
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
                    note(line.page, NoteKind.OTHER, "para.unindented_top", bare[:40])
                )
            paras.append(
                Paragraph(
                    text=text, page=line.page, kind=kind, font_size=line.font_size, y0=line.y0
                )
            )
        else:
            paras[-1].text, hyphen_note = dehyphenator.join(paras[-1].text, text, line.page)
            if hyphen_note:
                notes.append(hyphen_note)
        prev = line
    paras += captions
    paras.extend(quote_paragraphs(quote, dehyphenator, layout.right))

    paras = _without_false_verse(paras)

    if paras and paras[-1].kind == ParagraphKind.SCENE_BREAK:
        paras.pop()
    if not layout.justified and not uses_indent and layout.paragraph_gap is None and paras:
        notes.append(
            note(paras[0].page, NoteKind.OTHER, "para.ragged")
        )
    if summary := dehyphenator.summary():
        notes.append(summary)
    return paras, notes


_VERSE = (ParagraphKind.POEM, ParagraphKind.VERSE, ParagraphKind.ATTRIBUTION)


def _without_false_verse(paras: list[Paragraph]) -> list[Paragraph]:
    """Short lines with formulas or numbered items are exercises, not verse."""
    out: list[Paragraph] = []
    for p in paras:
        lines = p.text.split("\n")
        if p.kind in _VERSE and any(FORMULA.search(ln) or _ITEM.match(plain(ln).lstrip()) for ln in lines):
            out += [replace(p, text=ln, kind=ParagraphKind.TEXT) for ln in lines if ln.strip()]
        else:
            out.append(p)
    return out
