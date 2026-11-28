"""Runs the stages in order. Pure: bytes in, bytes + notes out."""

from __future__ import annotations

from dataclasses import dataclass

from . import chapters, clean, epub, extract, footnotes, paragraphs
from .models import Note, RawLine


@dataclass(slots=True)
class Result:
    epub: bytes
    notes: list[Note]


def convert(
    pdf_bytes: bytes,
    *,
    title: str,
    author: str | None = None,
    cover_page: int | None = 0,
) -> Result:
    """Convert a PDF to EPUB. `cover_page=None` means no cover."""
    lines = extract.extract_lines(pdf_bytes)
    if cover_page is not None:
        lines = [line for line in lines if line.page != cover_page]
    return convert_lines(
        lines,
        title=title,
        author=author,
        cover_jpeg=(
            extract.render_page_jpeg(pdf_bytes, cover_page)
            if cover_page is not None
            else None
        ),
    )


def convert_lines(
    lines: list[RawLine],
    *,
    title: str,
    author: str | None = None,
    cover_jpeg: bytes | None = None,
) -> Result:
    """Everything after extraction. Usable with lines loaded from JSON."""
    # File names like "წიგნი .pdf" leave stray spaces (EPUBCheck NCX-004).
    title = title.strip()
    author = author.strip() if author else None
    notes: list[Note] = []

    lines, n = clean.remove_page_furniture(lines)
    notes += n
    lines, fns, n = footnotes.extract_footnotes(lines)
    notes += n
    paras, n = paragraphs.build_paragraphs(lines)
    notes += n
    chaps, n = chapters.split_chapters(paras, default_title=title, footnotes=fns)
    notes += n

    book = epub.build_epub(chaps, title=title, author=author, cover_jpeg=cover_jpeg)
    return Result(epub=book, notes=notes)
