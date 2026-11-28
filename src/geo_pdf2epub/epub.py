"""Chapters -> EPUB bytes."""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from html import escape

from ebooklib import epub

from .models import (
    BOLD_OFF,
    BOLD_ON,
    FOOTNOTE_REF,
    ITALIC_OFF,
    ITALIC_ON,
    STYLE_MARK,
    Chapter,
    ParagraphKind,
    plain,
)

_CSS = """
body { line-height: 1.5; }
p { margin: 0; text-indent: 1.5em; text-align: justify; }
h1 + p, h2 + p, hr + p, blockquote + p { text-indent: 0; }
h1 { text-align: center; margin: 2em 0 1em; }
hr { border: none; text-align: center; margin: 1em 0; }
hr::after { content: "* * *"; }
a.noteref { text-decoration: none; }
section.footnotes { margin-top: 2em; border-top: 1px solid; font-size: 0.85em; }
section.footnotes p { text-indent: 0; }
blockquote { margin: 1.5em 2em; font-size: 0.9em; }
blockquote p:first-child, blockquote p.verse, blockquote p.attribution { text-indent: 0; }
p.verse { text-align: left; margin: 0.5em 0; }
p.attribution { text-align: right; font-style: italic; margin-top: 0.5em; }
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


def _styled(text: str, render: Callable[[str], str]) -> str:
    """Turn style markers into well-nested <b>/<i> around rendered text.

    Markers switch styles on and off independently, which can overlap
    ("<b>a<i>b</b>c</i>"). Instead, whenever the style changes before
    visible text, all open tags are closed and the new ones opened, so the
    XHTML is always valid; empty runs produce no tags.
    """
    out: list[str] = []
    want = {"b": False, "i": False}
    open_: tuple[str, ...] = ()
    for piece in re.split(f"({STYLE_MARK.pattern})", text):
        if piece in (BOLD_ON, BOLD_OFF):
            want["b"] = piece == BOLD_ON
        elif piece in (ITALIC_ON, ITALIC_OFF):
            want["i"] = piece == ITALIC_ON
        elif piece:
            tags = tuple(t for t in ("b", "i") if want[t])
            if tags != open_ and piece.strip():  # spaces don't split a run
                out.extend(f"</{t}>" for t in reversed(open_))
                out.extend(f"<{t}>" for t in tags)
                open_ = tags
            out.append(render(piece))
    out.extend(f"</{t}>" for t in reversed(open_))
    return "".join(out)


def _chapter_html(
    chapter: Chapter, file: str, targets: dict[int, tuple[str, str]]
) -> str:
    def inline(text: str) -> str:
        """Escape text; footnote tokens become links, style markers <b>/<i>."""
        return _styled(text, links)

    def links(text: str) -> str:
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
    in_quote = False
    for paragraph in chapter.paragraphs:
        if paragraph.kind.quoted != in_quote:
            in_quote = paragraph.kind.quoted
            parts.append('<blockquote class="epigraph">' if in_quote else "</blockquote>")
        match paragraph.kind:
            case ParagraphKind.QUOTE:
                parts.append(f"<p>{inline(paragraph.text)}</p>")
            case ParagraphKind.VERSE:
                lines = "<br/>".join(inline(ln) for ln in paragraph.text.split("\n"))
                parts.append(f'<p class="verse">{lines}</p>')
            case ParagraphKind.ATTRIBUTION:
                parts.append(f'<p class="attribution">{inline(paragraph.text)}</p>')
            case ParagraphKind.SCENE_BREAK:
                parts.append("<hr/>")
            case ParagraphKind.HEADING:
                # Headings are styled by CSS; PDF bold on them would double up.
                parts.append(f"<h2>{inline(plain(paragraph.text))}</h2>")
            case ParagraphKind.TEXT:
                parts.append(f"<p>{inline(paragraph.text)}</p>")
    if in_quote:
        parts.append("</blockquote>")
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
