"""Data types passed between pipeline stages.

Every stage takes plain data in and returns plain data out (plus Notes).
Nothing here touches files, so each stage is easy to test.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import StrEnum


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


@dataclass(slots=True)
class Paragraph:
    text: str
    page: int  # page where the paragraph starts
    kind: ParagraphKind = ParagraphKind.TEXT


@dataclass(slots=True)
class Chapter:
    title: str
    paragraphs: list[Paragraph] = field(default_factory=list)


class NoteKind(StrEnum):
    HYPHEN = "hyphen"
    HEADING = "heading"
    HEADER_FOOTER = "header_footer"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class Note:
    """An uncertain decision a stage made, written to the report."""

    page: int
    kind: NoteKind
    context: str  # the text the decision was about
    decision: str  # what we chose and why


# --- JSON (for --dump-lines and test fixtures) -----------------------------


def lines_to_json(lines: list[RawLine]) -> str:
    return json.dumps([asdict(line) for line in lines], ensure_ascii=False, indent=1)


def lines_from_json(data: str) -> list[RawLine]:
    return [RawLine(**item) for item in json.loads(data)]
