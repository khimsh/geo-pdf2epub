"""Chapters -> EPUB bytes."""

from __future__ import annotations

import io
import re
from html import escape

from ebooklib import epub

from .models import FOOTNOTE_REF, Chapter, ParagraphKind

_CSS = """
body { line-height: 1.5; }
p { margin: 0; text-indent: 1.5em; text-align: justify; }
h1 + p, h2 + p, hr + p { text-indent: 0; }
h1 { text-align: center; margin: 2em 0 1em; }
hr { border: none; text-align: center; margin: 1em 0; }
hr::after { content: "* * *"; }
a.noteref { text-decoration: none; }
section.footnotes { margin-top: 2em; border-top: 1px solid; font-size: 0.85em; }
section.footnotes p { text-indent: 0; }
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

    files = [f"chapter_{number:03}.xhtml" for number in range(1, len(chapters) + 1)]
    # footnote id -> (label, file holding its text), for links across files
    targets = {
        fn.id: (fn.label, file)
        for chapter, file in zip(chapters, files)
        for fn in chapter.footnotes
    }
    items: list[epub.EpubHtml] = []
    for chapter, file in zip(chapters, files):
        item = epub.EpubHtml(title=chapter.title, file_name=file, lang=language)
        item.content = _chapter_html(chapter, file, targets)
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


def _chapter_html(
    chapter: Chapter, file: str, targets: dict[int, tuple[str, str]]
) -> str:
    def inline(text: str) -> str:
        """Escape text and turn footnote tokens into EPUB 3 noteref links."""

        def link(m: re.Match[str]) -> str:
            fid = int(m.group(1))
            label, target = targets.get(fid, ("?", file))
            href = f"#fn{fid}" if target == file else f"{target}#fn{fid}"
            return (
                f'<a class="noteref" epub:type="noteref" id="fnref{fid}" '
                f'href="{href}"><sup>{escape(label)}</sup></a>'
            )

        return FOOTNOTE_REF.sub(link, escape(text))

    # A section that opens with its own headings (a title page) needs no h1.
    starts_with_heading = bool(chapter.paragraphs) and (
        chapter.paragraphs[0].kind == ParagraphKind.HEADING
    )
    parts = [] if starts_with_heading else [f"<h1>{escape(chapter.title)}</h1>"]
    for paragraph in chapter.paragraphs:
        match paragraph.kind:
            case ParagraphKind.SCENE_BREAK:
                parts.append("<hr/>")
            case ParagraphKind.HEADING:
                parts.append(f"<h2>{inline(paragraph.text)}</h2>")
            case ParagraphKind.TEXT:
                parts.append(f"<p>{inline(paragraph.text)}</p>")
    if chapter.footnotes:
        parts.append('<section class="footnotes" epub:type="footnotes">')
        for fn in chapter.footnotes:
            parts.append(
                f'<aside epub:type="footnote" id="fn{fn.id}"><p>'
                f'<a href="#fnref{fn.id}">{escape(fn.label)}</a> {inline(fn.text)}'
                "</p></aside>"
            )
        parts.append("</section>")
    return "\n".join(parts)
