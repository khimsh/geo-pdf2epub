"""Chapters -> EPUB bytes."""

from __future__ import annotations

import io
from html import escape

from ebooklib import epub

from .models import Chapter, ParagraphKind

_CSS = """
body { line-height: 1.5; }
p { margin: 0; text-indent: 1.5em; text-align: justify; }
h1 + p, h2 + p, hr + p { text-indent: 0; }
h1 { text-align: center; margin: 2em 0 1em; }
hr { border: none; text-align: center; margin: 1em 0; }
hr::after { content: "* * *"; }
"""


def build_epub(
    chapters: list[Chapter],
    *,
    title: str,
    author: str | None = None,
    language: str = "ka",
    cover_jpeg: bytes | None = None,
    identifier: str | None = None,
) -> bytes:
    book = epub.EpubBook()
    book.set_identifier(identifier or f"geo-pdf2epub:{title}")
    book.set_title(title)
    book.set_language(language)
    if author:
        book.add_author(author)
    if cover_jpeg:
        book.set_cover("cover.jpg", cover_jpeg)

    style = epub.EpubItem(
        uid="style", file_name="style.css", media_type="text/css", content=_CSS
    )
    book.add_item(style)

    items: list[epub.EpubHtml] = []
    for number, chapter in enumerate(chapters, start=1):
        item = epub.EpubHtml(
            title=chapter.title, file_name=f"chapter_{number:03}.xhtml", lang=language
        )
        item.content = _chapter_html(chapter)
        item.add_item(style)
        book.add_item(item)
        items.append(item)

    book.toc = items
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", *items]

    buffer = io.BytesIO()
    epub.write_epub(buffer, book)
    return buffer.getvalue()


def _chapter_html(chapter: Chapter) -> str:
    parts = [f"<h1>{escape(chapter.title)}</h1>"]
    for paragraph in chapter.paragraphs:
        match paragraph.kind:
            case ParagraphKind.SCENE_BREAK:
                parts.append("<hr/>")
            case ParagraphKind.HEADING:
                parts.append(f"<h2>{escape(paragraph.text)}</h2>")
            case ParagraphKind.TEXT:
                parts.append(f"<p>{escape(paragraph.text)}</p>")
    return "\n".join(parts)
