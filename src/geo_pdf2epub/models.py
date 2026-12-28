"""Data types passed between pipeline stages.

Every stage takes plain data in and returns plain data out (plus Notes).
Nothing here touches files, so each stage is easy to test.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from enum import StrEnum

# The font name of lines read from a picture's ActualText (extract.py):
# words Word drew as pictures, their size only a guess from the height.
PICTURE_FONT = "picture"


@dataclass(frozen=True, slots=True)
class RawLine:
    """One line of text as PyMuPDF sees it, with its position on the page.

    Coordinates are in PDF points (1/72 inch), origin at the top-left,
    y grows downward.
    """

    page: int  # 0-based page index
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    font_size: float  # size of the span with the most characters
    font: str
    bold: bool = False
    italic: bool = False
    # Numbers printed raised (superscript) in this line: footnote markers,
    # whatever the spacing around them.
    raised: tuple[str, ...] = ()

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0


class ParagraphKind(StrEnum):
    TEXT = "text"
    HEADING = "heading"
    SCENE_BREAK = "scene_break"  # "* * *" or a large gap
    # Epigraphs and quoted passages (smaller type than the body):
    QUOTE = "quote"  # prose
    VERSE = "verse"  # poem lines, separated by "\n"
    ATTRIBUTION = "attribution"  # "დჰამაპადა (93)"
    # A poem in body-size type inside the text (verse.py); lines split by "\n".
    POEM = "poem"
    # A picture; the text is its file name in the EPUB (PageImage.name).
    IMAGE = "image"
    # Plays (plays.py): a speech, its speaker marked with SPEAKER_ON/OFF and
    # verse lines split by "\n"; and a stage direction.
    SPEECH = "speech"
    STAGE = "stage"
    # Pages laid out in columns and boxes (regions.py): the text of a picture,
    # and a table, its rows split by "\n" and cells by "\t".
    CAPTION = "caption"
    TABLE = "table"

    @property
    def quoted(self) -> bool:
        return self in (ParagraphKind.QUOTE, ParagraphKind.VERSE, ParagraphKind.ATTRIBUTION)


@dataclass(slots=True)
class Paragraph:
    text: str
    page: int  # page where the paragraph starts
    kind: ParagraphKind = ParagraphKind.TEXT
    font_size: float = 0.0  # of its first line; tells heading levels apart
    y0: float = 0.0  # top of its first line; places pictures between paragraphs
    box: int = 0  # paragraphs in one framed box share a number; 0: in no box


@dataclass(frozen=True, slots=True)
class Bookmark:
    """An entry of the PDF's outline (the bookmarks panel)."""

    level: int  # 1 = top
    title: str
    page: int  # 0-based


@dataclass(frozen=True, slots=True)
class PageImage:
    """A picture placed on a page, with its box in PDF points."""

    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    key: int  # the same picture placed twice has the same key (PDF xref)
    data: bytes = field(repr=False)
    ext: str = "jpg"  # "jpg" or "png"
    scale: float = 1.0  # shown width as a share of the text width
    side: str = ""  # "left"/"right" when text runs beside it (images.py)
    needed: bool = False  # it stands for text (loose.py): kept however small

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def box(self) -> Box:
        return self.x0, self.y0, self.x1, self.y1

    @property
    def name(self) -> str:
        return f"images/image_{self.key:04}.{self.ext}"


Box = tuple[float, float, float, float]  # x0, y0, x1, y1 in PDF points


@dataclass(frozen=True, slots=True)
class Grid:
    """A table drawn with lines. `rows` is None when cells are merged or hold
    something other than text: it can only be shown as a picture."""

    box: Box
    rows: tuple[tuple[str, ...], ...] | None


@dataclass(frozen=True, slots=True)
class PageShapes:
    """What is drawn on a page besides text (extract.page_shapes)."""

    width: float
    height: float
    pictures: tuple[Box, ...] = ()  # photographs and drawings
    frames: tuple[Box, ...] = ()  # boxes and coloured panels
    grids: tuple[Grid, ...] = ()


@dataclass(frozen=True, slots=True)
class Footnote:
    """A footnote moved out of the page body.

    Its marker in the body text is replaced by `footnote_ref(id)`, a token
    the EPUB stage turns into a link. `id` is unique in the book; `label` is
    what the book printed ("9"), which may restart per chapter.
    """

    id: int
    label: str
    text: str
    page: int


@dataclass(frozen=True, slots=True)
class Crop:
    """A strip of a PDF page for the review page, around what a note is about.

    `boxes` are the highlighted spots as (x0, y0, x1, y1) shares of the
    image's width and height. Without boxes it's the whole page; `missed`
    says that's because the text wasn't found, not by design (a picture).
    """

    jpeg: bytes = field(repr=False)
    boxes: tuple[tuple[float, float, float, float], ...] = ()
    missed: bool = False


@dataclass(frozen=True, slots=True)
class Look:
    """Where to look on a page: `anchor` is highlighted; when `near` is
    given, the anchor hit with a `near` hit just around it wins, and that
    one is highlighted too ("და-" at a line end, "დუმდა" below it).
    `below`: the near text must be on a later line (a word split by a line
    break), not beside the anchor ("ნელ-ნელა" on one line is another spot)."""

    page: int
    anchor: str
    near: str = ""
    below: bool = False


# Private-use characters: never in real text, not letters, survive joining.
_REF_OPEN, _REF_CLOSE = "\ue000", "\ue001"
FOOTNOTE_REF = re.compile(f"{_REF_OPEN}(\\d+){_REF_CLOSE}")


def footnote_ref(footnote_id: int) -> str:
    return f"{_REF_OPEN}{footnote_id}{_REF_CLOSE}"


# A picture floated beside a paragraph's text, placed at its start.
_IMG_OPEN, _IMG_CLOSE = "\ue002", "\ue003"
IMAGE_REF = re.compile(f"{_IMG_OPEN}(\\d+){_IMG_CLOSE}")


def image_ref(key: int) -> str:
    return f"{_IMG_OPEN}{key}{_IMG_CLOSE}"


# A formula shown as a small picture (formulas.py): one character for each, from
# a private plane, so that it goes through every stage like a letter would.
FORMULA = re.compile("[\U000F0000-\U000FFFFD]")


def formula_char(number: int) -> str:
    return chr(0xF0000 + number)


@dataclass(frozen=True, slots=True)
class Formula:
    page: int
    box: Box
    baseline: float
    size: float  # of its type, in points
    reading: str  # in one line, for screen readers and contents
    data: bytes = field(default=b"", repr=False)  # PNG

    @property
    def name(self) -> str:
        return f"images/formula_{hashlib.sha1(self.data).hexdigest()[:16]}.png"


def read_out(text: str, formulas: Sequence[Formula]) -> str:
    """Text with its formulas in words, where a picture can't be shown."""
    return FORMULA.sub(lambda m: f" {formulas[ord(m[0]) - 0xF0000].reading} ", text)


# Inline bold/italic from the PDF, kept in the text as private-use markers
# that switch a style on or off. They travel through every stage with the
# text; compare text with `plain()`, and epub.py turns them into <b>/<i>.
BOLD_ON, BOLD_OFF, ITALIC_ON, ITALIC_OFF = "\ue010", "\ue011", "\ue012", "\ue013"
# Letter-spaced emphasis, rejoined into words (spacing.py).
SPACED_ON, SPACED_OFF = "\ue014", "\ue015"
# A speaker's name opening a speech in a play (plays.py).
SPEAKER_ON, SPEAKER_OFF = "\ue016", "\ue017"
STYLE_CHARS = "\ue010-\ue017"  # for regex character classes
STYLE_MARK = re.compile(f"[{STYLE_CHARS}]")


_BOLD_MARK = re.compile(f"[{BOLD_ON}{BOLD_OFF}]")


def without_bold(text: str) -> str:
    """Text for a heading: bold is the heading's own style, italics stay."""
    return IMAGE_REF.sub("", _BOLD_MARK.sub("", text))


def plain(text: str) -> str:
    """Text without style markers, for matching and comparing."""
    return IMAGE_REF.sub("", STYLE_MARK.sub("", text))


# A line that is only a scene-break ornament: "* * *", "•••", "#".
SCENE_MARK = re.compile(r"[*•·#~\s]+")


def is_scene_mark(text: str) -> bool:
    return SCENE_MARK.fullmatch(plain(text)) is not None and bool(text.strip())


# "თავი I", "თავი 12", "თავი პირველი", "ნაწილი მეორე", "I", "12", "ეპილოგი";
# in plays "მოქმედება პირველი", "სურათი II", and the ordinal first:
# "პირველი სურათი", "მეორე მოქმედება".
_PART_WORDS = r"(?:თავი|ნაწილი|წიგნი|მოქმედება|სურათი|სცენა|აქტი)"
CHAPTER_TEXT = re.compile(
    rf"(?:{_PART_WORDS}(?:\s+\S+.*|[IVXLC]+\.?|\d+\.?)|(?:პირველი|მე\S+ე)\s+{_PART_WORDS}"
    r"|[IVXLC]+\.?|\d{1,3}\.?|პროლოგი\S*|ეპილოგი\S*)",
    re.IGNORECASE,
)


def is_chapter_text(text: str) -> bool:
    return CHAPTER_TEXT.fullmatch(plain(text).strip()) is not None


@dataclass(slots=True)
class Chapter:
    title: str
    paragraphs: list[Paragraph] = field(default_factory=list)
    footnotes: list[Footnote] = field(default_factory=list)
    # 1 = top of the table of contents; a play's acts are 2 and scenes 3.
    # A chapter with no paragraphs (an act right before its first scene)
    # gets no file of its own.
    level: int = 1
    # The title as printed, with its italics (style markers), for the
    # chapter's own heading; `title` is plain, for the table of contents.
    heading: str = ""


class NoteKind(StrEnum):
    HYPHEN = "hyphen"
    HEADING = "heading"
    HEADER_FOOTER = "header_footer"
    FOOTNOTE = "footnote"
    METADATA = "metadata"
    VERSE = "verse"
    IMAGE = "image"
    TYPOGRAPHY = "typography"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class Note:
    """An uncertain decision a stage made, written to the report."""

    page: int
    kind: NoteKind
    context: str  # the text the decision was about
    decision: str  # what we chose and why, in English
    # Message key and values, for the report in other languages (messages.py).
    key: str = ""
    params: tuple[tuple[str, object], ...] = ()


# --- JSON (for --dump-lines and test fixtures) -----------------------------


def lines_to_json(lines: list[RawLine]) -> str:
    return json.dumps([asdict(line) for line in lines], ensure_ascii=False, indent=1)


def lines_from_json(data: str) -> list[RawLine]:
    return [
        RawLine(**{**item, "raised": tuple(item.get("raised", ()))}) for item in json.loads(data)
    ]
