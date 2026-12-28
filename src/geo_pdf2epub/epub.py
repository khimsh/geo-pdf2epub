"""Chapters -> EPUB bytes."""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable, Sequence
from typing import Any
from html import escape

from ebooklib import epub

from .metadata import Metadata
from .models import (
    BOLD_OFF,
    BOLD_ON,
    FOOTNOTE_REF,
    FORMULA,
    IMAGE_REF,
    ITALIC_OFF,
    ITALIC_ON,
    SPACED_OFF,
    SPACED_ON,
    SPEAKER_OFF,
    SPEAKER_ON,
    STYLE_MARK,
    Chapter,
    Footnote,
    Formula,
    PageImage,
    ParagraphKind,
    plain,
    without_bold,
)

_CSS = """
body { line-height: 1.2; }
p { margin: 0; text-indent: 1.5em; text-align: justify; }
h1 { text-align: center; margin: 2em 0 1em; }
h1.part { margin-bottom: 0; }
hr { border: none; text-align: center; margin: 1em 0; }
hr::after { content: "* * *"; }
sup { font-size: 0.7em; line-height: 0; vertical-align: super; }
a.noteref { color: #1a5fb4; text-decoration: underline; }
ol.notes { list-style: none; margin: 0; padding: 0; }
ol.notes li { margin: 0 0 0.7em; text-align: left; }
a.backlink { color: #1a5fb4; text-decoration: underline; }
blockquote { margin: 1.5em 2em; font-size: 0.9em; }
blockquote p:first-child, blockquote p.verse, blockquote p.attribution { text-indent: 0; }
p.verse { text-align: left; margin: 0.5em 0; }
p.attribution { text-align: right; font-style: italic; margin-top: 0.5em; }
p.poem { text-indent: 0; text-align: left; margin: 1em 0 1em 2em; }
section.titlepage { text-align: center; margin-top: 15%; }
section.titlepage p { text-indent: 0; text-align: center; }
section.titlepage p.author { font-size: 1.3em; margin-bottom: 1em; }
section.titlepage h1 { font-size: 2em; margin: 0 0 2em; }
section.titlepage p.credit { margin: 0.3em 0; }
section.titlepage p.publisher { margin-top: 3em; }
span.spaced { letter-spacing: 0.15em; }
p.speech { text-indent: 0; margin-top: 0.4em; }
b.speaker { font-weight: bold; }
p.stage { text-indent: 0; font-style: italic; margin: 0.6em 0 0.6em 1.5em; }
img.float-left { float: left; margin: 0.2em 0.8em 0.2em 0; }
img.float-right { float: right; margin: 0.2em 0 0.2em 0.8em; }
figure.image { margin: 1em 0; text-align: center; page-break-inside: avoid; break-inside: avoid; }
p.formula { text-indent: 0; text-align: center; margin: 0.5em 0; }
p.maths { text-align: left; margin: 0.5em 0; }
p.exercise { text-indent: 0; margin: 1.2em 0 0.5em; }
p.entry { text-indent: -1.2em; margin: 0.6em 0 0 1.2em; }
p.term { text-indent: 0; margin: 1.2em 0 0.3em; page-break-after: avoid; break-after: avoid; }
span.item { white-space: nowrap; }
p.caption { text-indent: 0; text-align: center; font-size: 0.85em; margin: 0 0 1em; }
aside.box { border: 1px solid #999; border-radius: 0.4em; padding: 0.5em 0.8em; margin: 1em 0; }
aside.box p { text-indent: 0; margin: 0.3em 0; }
table { border-collapse: collapse; margin: 1em auto; font-size: 0.85em; }
td { border: 1px solid #999; padding: 0.2em 0.5em; text-align: center; }
figure.image img { max-width: 100%; max-height: 95vh; height: auto; object-fit: contain; }
"""


# E-readers load one XHTML file at a time; big files make page turns slow,
# and older readers (Adobe RMSDK, old Kobos) reject files over ~300 KB. Long
# chapters are split into files of about this many bytes of text (markup
# adds ~15%).
PART_BYTES = 150_000
# Prefer cutting at a scene break; past this many bytes, cut at any paragraph.
PART_BYTES_MAX = 220_000
# The markup of a formula's picture.
_FORMULA_BYTES = 200


# Where a long chapter may be cut when no scene break comes.
_CUTTABLE = (ParagraphKind.TEXT, ParagraphKind.SPEECH, ParagraphKind.STAGE)


def split_parts(chapter: Chapter, budget: int = PART_BYTES) -> list[Chapter]:
    """Split a long chapter into parts, preferably at scene breaks.

    Each part keeps the chapter's title. A cut never falls inside a block
    quote. Footnotes aren't carried: they all go to the notes at the end.
    """
    hard = budget * PART_BYTES_MAX // PART_BYTES
    parts: list[Chapter] = [Chapter(title=chapter.title, heading=chapter.heading)]
    size = 0
    for i, p in enumerate(chapter.paragraphs):
        prev = chapter.paragraphs[i - 1] if i else None
        poem = ParagraphKind.POEM
        can_cut = bool(parts[-1].paragraphs) and not (
            prev is not None
            and (p.kind.quoted and prev.kind.quoted or p.kind == poem and prev.kind == poem)
        )
        if can_cut and (
            (size >= budget and p.kind == ParagraphKind.SCENE_BREAK)
            or (size >= hard and p.kind in _CUTTABLE)
        ):
            parts.append(Chapter(title=chapter.title, heading=chapter.heading))
            size = 0
        parts[-1].paragraphs.append(p)
        size += len(p.text.encode()) + _FORMULA_BYTES * len(FORMULA.findall(p.text))

    return parts


def build_epub(
    chapters: list[Chapter],
    *,
    title: str,
    meta: Metadata | None = None,
    cover_jpeg: bytes | None = None,
    images: list[PageImage] | None = None,
    title_page: bool = False,
    formulas: Sequence[Formula] | None = None,
) -> bytes:
    meta = meta or Metadata(title=title)
    book = epub.EpubBook()
    book.set_identifier(meta.identifier())
    book.set_title(title)
    book.set_language(meta.language)
    if meta.author:
        book.add_author(meta.author, role="aut", uid="author")
    # EPUB 3 contributors, each with a MARC relator role refining it:
    # trl = translator, ill = illustrator, trc = transcriber (who made the
    # digital file).
    for uid, name, role in (
        ("translator", meta.translator, "trl"),
        ("illustrator", meta.illustrator, "ill"),
        ("digitizer", meta.digitizer, "trc"),
    ):
        if name:
            book.add_metadata("DC", "contributor", name, {"id": uid})
            book.add_metadata(
                None,
                "meta",
                role,
                {"refines": f"#{uid}", "property": "role", "scheme": "marc:relators"},
            )
    for field in ("publisher", "date", "description"):
        if value := getattr(meta, field):
            book.add_metadata("DC", field, value)
    if cover_jpeg:
        book.set_cover("cover.jpg", cover_jpeg)
    for prop, value in accessibility(has_images=bool(images or formulas)):
        book.add_metadata(None, "meta", value, {"property": prop})

    scales: dict[str, float] = {}
    for img in images or []:
        media = "image/png" if img.ext == "png" else "image/jpeg"
        book.add_item(
            epub.EpubImage(uid=f"image{img.key}", file_name=img.name, media_type=media, content=img.data)
        )
        scales[img.name] = img.scale

    formulas = formulas or []
    shown = {
        ord(c) - 0xF0000 for ch in chapters
        for t in (ch.heading, *(p.text for p in ch.paragraphs), *(fn.text for fn in ch.footnotes))
        for c in FORMULA.findall(t or "")
    }
    for name, data in {formulas[n].name: formulas[n].data for n in sorted(shown)}.items():
        uid = name.rsplit("/", 1)[-1].removesuffix(".png")
        book.add_item(epub.EpubImage(uid=uid, file_name=name, media_type="image/png", content=data))

    style = epub.EpubItem(
        uid="style", file_name="style.css", media_type="text/css", content=_CSS
    )
    book.add_item(style)

    # (part, file, is first part of its chapter); chapter_001.xhtml,
    # then chapter_001_002.xhtml ... for the rest of a long chapter.
    # A chapter with no paragraphs (an act right before its first scene)
    # gets no file: its title is printed above the next chapter's, and its
    # entry in the table of contents points there.
    files: list[tuple[Chapter, str, bool]] = []
    first_file: dict[int, str] = {}  # chapter index -> its file, or the next one's
    pending: list[Chapter] = []  # empty chapters waiting for the next file
    above: dict[str, list[Chapter]] = {}  # file -> titles to print above its own
    for number, chapter in enumerate(chapters, start=1):
        if not chapter.paragraphs:
            pending.append(chapter)
            continue
        for k, part in enumerate(split_parts(chapter), start=1):
            name = f"chapter_{number:03}.xhtml" if k == 1 else f"chapter_{number:03}_{k:03}.xhtml"
            files.append((part, name, k == 1))
        opening = f"chapter_{number:03}.xhtml"
        above[opening] = pending
        for i in range(len(first_file), number):
            first_file[i] = opening
        pending = []
    # All footnotes go to one notes file at the end of the book, numbered
    # 1, 2, 3 … in reading order: the PDF's own labels restart on every
    # page or chapter, or are asterisks, and wouldn't be unique.
    numbers, sources = _note_numbers(files, above)
    by_id = {fn.id: fn for ch in chapters for fn in ch.footnotes}
    for fid in by_id:  # a note whose marker was lost still gets listed
        numbers.setdefault(fid, len(numbers) + 1)
    items: list[epub.EpubHtml] = []
    dictionary = sum(map(_entries, chapters)) >= MIN_ENTRIES
    for part, file, first in files:
        item = epub.EpubHtml(title=part.title, file_name=file, lang=meta.language)
        item.content = _chapter_html(
            part,
            file,
            numbers,
            continued=not first,
            scales=scales,
            above=above.get(file, []),
            floats={img.key: img for img in images or [] if img.side},
            entries=dictionary and _entries(part) > 0,
        )
        item.content = _with_formulas(item.content, formulas)
        item.add_item(style)
        book.add_item(item)
        items.append(item)
    toc = _toc(chapters, first_file)
    if by_id:
        notes = epub.EpubHtml(
            uid="notes", title=NOTES_TITLE, file_name=NOTES_FILE, lang=meta.language
        )
        ordered = sorted(by_id.values(), key=lambda fn: numbers[fn.id])
        notes.content = _with_formulas(_notes_html(ordered, numbers, sources), formulas)
        notes.add_item(style)
        book.add_item(notes)
        items.append(notes)
        toc.append(epub.Link(NOTES_FILE, NOTES_TITLE, "notes"))

    book.toc = toc
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    front: list[epub.EpubHtml | str] = []
    if title_page:
        page = epub.EpubHtml(
            uid="titlepage", title=title, file_name="title.xhtml", lang=meta.language
        )
        page.content = title_page_html(title, meta)
        page.add_item(style)
        book.add_item(page)
        front.append(page)
    book.spine = [*front, "nav", *items]

    buffer = io.BytesIO()
    epub.write_epub(buffer, book)
    return compress(buffer.getvalue())


# Signs of a formula; one with this many in a short paragraph is mostly formulas.
_SIGN = re.compile("[=<>≤≥≠±∓∪∩⊂⊄∈⋅⇔⇒]|[\U000F0000-\U000FFFFD]")
MATHS_SIGNS = 3
# An exercise's number, "4.47.", often set right against what follows it.
_EXERCISE = re.compile(rf"({BOLD_ON}\d{{1,3}}\.\d{{1,3}}\.{BOLD_OFF})\s*")
# A formula with the number before it and the mark after it.
_ITEM = re.compile(rf"(?:(\d{{1,2}}\))\s*)?({FORMULA.pattern})(?:\s*([;.,](?!\w)))?")
_ITEM_WIDTH = 18  # em; a wider one has to be free to start a new line
_NUMBERED = re.compile(r"(?:\d{1,3}\.)*\d{1,3}[.)]")


def _is_maths(text: str) -> bool:
    """Mostly formulas: spread to fill the line, their signs drift apart."""
    text = plain(text)
    return (signs := len(_SIGN.findall(text))) >= MATHS_SIGNS and signs * 5 >= len(text.split())


def _with_formulas(html: str, formulas: Sequence[Formula]) -> str:
    """Formulas as pictures that grow with the type and stand on its line."""

    def picture(m: re.Match[str]) -> str:
        f = formulas[ord(m[2]) - 0xF0000]
        height, below = f.box[3] - f.box[1] + 0.6, f.box[3] + 0.3 - f.baseline
        image = (
            f'<img class="formula" src="{f.name}" alt="{escape(f.reading, quote=True)}" '
            f'style="height: {height / f.size:.2f}em; vertical-align: {-below / f.size:.2f}em"/>'
        )
        number, mark = f"{m[1]}\u00a0" if m[1] else "", m[3] or ""
        if not number and not mark:
            return image
        if (f.box[2] - f.box[0]) / f.size > _ITEM_WIDTH:
            return f"{m[1] + ' ' if m[1] else ''}{image}{mark}"
        return f'<span class="item">{number}{image}{mark}</span>'

    return _ITEM.sub(picture, html)


# Image formats that are compressed already: deflating them gains nothing.
_PACKED = (".jpg", ".jpeg", ".png", ".gif", ".webp")


def compress(book: bytes) -> bytes:
    """The EPUB with its files deflated; `mimetype` stays first and stored.

    ebooklib (0.21) writes every file stored, uncompressed: it gives each
    its own ZipInfo, which ignores the archive's ZIP_DEFLATED. Georgian
    text, three bytes a letter in UTF-8, shrinks to about a fifth.
    """
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(book)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            stored = info.filename == "mimetype" or info.filename.lower().endswith(_PACKED)
            entry = zipfile.ZipInfo(info.filename, info.date_time)
            entry.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            dst.writestr(entry, src.read(info), compresslevel=9)
    return out.getvalue()


def accessibility(has_images: bool) -> list[tuple[str, str]]:
    """EPUB Accessibility discovery metadata: what a reader can rely on.

    Reading systems and stores show it, and the European Accessibility Act
    asks for it. It claims only what's true of every converted book; no
    conformance is claimed, since pictures have no text descriptions.
    """
    summary = (
        "PDF-იდან გადაყვანილი ტექსტი: სათაურები, სარჩევი და სქოლიოების ბმულები "
        "მონიშნულია, კითხვის რიგი PDF-ისაა."
    )
    if has_images:
        summary += " სურათებს ტექსტური აღწერა არ აქვს."
    return [
        ("schema:accessMode", "textual"),
        *([("schema:accessMode", "visual")] if has_images else []),
        ("schema:accessModeSufficient", "textual,visual" if has_images else "textual"),
        ("schema:accessibilityFeature", "structuralNavigation"),
        ("schema:accessibilityFeature", "tableOfContents"),
        ("schema:accessibilityFeature", "readingOrder"),
        ("schema:accessibilityHazard", "none"),
        ("schema:accessibilitySummary", summary),
    ]


# Credit labels on the generated title page, names in the nominative case.
_CREDIT_LABELS = (
    ("translator", "მთარგმნელი"),
    ("illustrator", "ილუსტრატორი"),
    ("digitizer", "ციფრული ვერსია"),
)


def title_page_html(title: str, meta: Metadata) -> str:
    """The generated title page: author, title, credits, publisher and year."""
    parts = ['<section class="titlepage" epub:type="titlepage">']
    if meta.author:
        parts.append(f'<p class="author">{escape(meta.author)}</p>')
    parts.append(f"<h1>{escape(title)}</h1>")
    for field, label in _CREDIT_LABELS:
        if name := getattr(meta, field):
            parts.append(f'<p class="credit">{label}: {escape(name)}</p>')
    imprint = ", ".join(v for v in (meta.publisher, meta.date) if v)
    if imprint:
        parts.append(f'<p class="publisher">{escape(imprint)}</p>')
    parts.append("</section>")
    return "\n".join(parts)


# Style marker -> (tag name, on?); tags open in this order, close in reverse.
_MARKERS = {
    BOLD_ON: ("b", True),
    BOLD_OFF: ("b", False),
    ITALIC_ON: ("i", True),
    ITALIC_OFF: ("i", False),
    SPACED_ON: ("span", True),
    SPACED_OFF: ("span", False),
    SPEAKER_ON: ("speaker", True),
    SPEAKER_OFF: ("speaker", False),
}
_OPEN = {"b": "<b>", "i": "<i>", "span": '<span class="spaced">', "speaker": '<b class="speaker">'}
_CLOSE = {"b": "</b>", "i": "</i>", "span": "</span>", "speaker": "</b>"}


_PARENS = re.compile(r"\([^()]*\)")


def _italic_parens(text: str) -> str:
    """Stage directions inside a speech, "(ჩუმად)", in italics."""
    return _PARENS.sub(lambda m: f"{ITALIC_ON}{m.group()}{ITALIC_OFF}", text)


NOTES_FILE = "notes.xhtml"
NOTES_TITLE = "შენიშვნები"


def _note_numbers(
    files: list[tuple[Chapter, str, bool]], above: dict[str, list[Chapter]]
) -> tuple[dict[int, int], dict[int, str]]:
    """Footnote id -> its number in reading order, and -> the file of its marker."""
    numbers: dict[int, int] = {}
    sources: dict[int, str] = {}
    for part, file, first in files:
        texts = [c.heading for c in above.get(file, [])]
        if first:
            texts.append(part.heading)
        texts += [p.text for p in part.paragraphs]
        for text in texts:
            for m in FOOTNOTE_REF.finditer(text or ""):
                fid = int(m.group(1))
                if fid not in numbers:
                    numbers[fid] = len(numbers) + 1
                    sources[fid] = file
    return numbers, sources


def _notes_html(
    footnotes: list[Footnote], numbers: dict[int, int], sources: dict[int, str]
) -> str:
    """The notes at the end of the book; each number links back to its marker."""
    parts = [
        '<section class="endnotes" epub:type="endnotes" role="doc-endnotes">',
        f"<h1>{NOTES_TITLE}</h1>",
        '<ol class="notes">',
    ]
    for fn in footnotes:
        n = numbers[fn.id]
        text = _styled(fn.text, lambda t: FOOTNOTE_REF.sub("", escape(t)))
        if fn.id in sources:
            back = f"{sources[fn.id]}#noteref{n}"
            parts.append(
                f'<li id="note{n}" epub:type="endnote">'
                f'<a class="backlink" href="{back}" role="doc-backlink">{n}.</a> {text} '
                f'<a class="backlink" href="{back}" role="doc-backlink" '
                f'aria-label="უკან ტექსტში">\u21a9\ufe0e</a></li>'
            )
        else:
            parts.append(
                f'<li id="note{n}" epub:type="endnote">{n}. {text}</li>'
            )
    parts += ["</ol>", "</section>"]
    return "\n".join(parts)


TocEntry = Any  # epub.Link, or (epub.Section, [entries]) for one with children


def _toc(chapters: list[Chapter], first_file: dict[int, str]) -> list[TocEntry]:
    """Nested table of contents from chapter levels.

    A chapter with deeper chapters after it becomes a section holding them,
    linked to its own file (or, for an empty act, its first scene's).
    """
    def build(start: int, level: int) -> tuple[list[TocEntry], int]:
        entries: list[TocEntry] = []
        i = start
        while i < len(chapters) and chapters[i].level >= level:
            chapter, href = chapters[i], first_file.get(i)
            if href is None:  # an empty chapter at the very end: nothing to link
                i += 1
                continue
            children, nxt = build(i + 1, chapter.level + 1)
            if children:
                entries.append((epub.Section(chapter.title, href=href), children))
            else:
                entries.append(epub.Link(href, chapter.title, f"toc{i}"))
            i = nxt
        return entries, i

    return build(0, 1)[0]


def _styled(text: str, render: Callable[[str], str]) -> str:
    """Turn style markers into well-nested <b>/<i>/<span> around rendered text.

    Markers switch styles on and off independently, which can overlap
    ("<b>a<i>b</b>c</i>"). Instead, whenever the style changes before
    visible text, all open tags are closed and the new ones opened, so the
    XHTML is always valid; empty runs produce no tags.
    """
    out: list[str] = []
    want = dict.fromkeys(_OPEN, False)
    open_: tuple[str, ...] = ()
    for piece in re.split(f"({STYLE_MARK.pattern})", text):
        if piece in _MARKERS:
            tag, on = _MARKERS[piece]
            want[tag] = on
        elif piece:
            tags = tuple(t for t in _OPEN if want[t])
            if tags != open_ and piece.strip():  # spaces don't split a run
                out.extend(_CLOSE[t] for t in reversed(open_))
                out.extend(_OPEN[t] for t in tags)
                open_ = tags
            out.append(render(piece))
    out.extend(_CLOSE[t] for t in reversed(open_))
    return "".join(out)


# A word in bold and what it means: "**აგენტ-ი** (აგენტისა) – ..."; or the
# word alone, its meaning in the paragraphs after it.
_ENTRY = re.compile(rf"\W?{BOLD_ON}[^\W\d][^{BOLD_OFF}]{{0,80}}{BOLD_OFF}(?=.*\w)", re.DOTALL)
_TERM = re.compile(rf"\W?{BOLD_ON}[^\W\d][^{BOLD_OFF}]{{0,80}}{BOLD_OFF}\W*(?:{BOLD_ON}[^{BOLD_OFF}]*{BOLD_OFF}\W*)*")
MIN_TERMS = 5  # in a chapter
MIN_ENTRIES = 100  # in a book


def _entries(chapter: Chapter) -> int:
    """How many entries a chapter has, if it's mostly entries."""
    texts = [p.text for p in chapter.paragraphs if p.kind == ParagraphKind.TEXT]
    found = sum(_ENTRY.match(t) is not None and not _TERM.fullmatch(t) for t in texts)
    return found if found >= 0.6 * len(texts) else 0


def _chapter_html(
    chapter: Chapter,
    file: str,
    numbers: dict[int, int],
    continued: bool = False,
    scales: dict[str, float] | None = None,
    above: list[Chapter] | None = None,
    floats: dict[int, PageImage] | None = None,
    entries: bool = False,
) -> str:
    """XHTML body of one file. A `continued` part of a chapter gets no h1.

    `scales` gives each picture's width as a share of the text width.
    `entries`: a dictionary's chapter, with a word to each paragraph.
    """
    terms = sum(p.kind == ParagraphKind.TEXT and _TERM.fullmatch(p.text) is not None for p in chapter.paragraphs)
    def inline(text: str) -> str:
        """Escape text; footnote tokens become links, style markers <b>/<i>."""
        return _styled(text, links)

    def links(text: str) -> str:
        """Escape text and turn footnote tokens into EPUB 3 noteref links."""

        def link(m: re.Match[str]) -> str:
            n = numbers.get(int(m.group(1)))
            if n is None:
                return ""
            return (
                f'<a class="noteref" epub:type="noteref" role="doc-noteref" id="noteref{n}" '
                f'href="{NOTES_FILE}#note{n}"><sup>{n}</sup></a>'
            )

        def picture(m: re.Match[str]) -> str:
            img = (floats or {}).get(int(m.group(1)))
            if img is None:
                return ""
            width = round(100 * img.scale)
            return (
                f'<img class="float-{img.side}" src="{escape(img.name)}" alt="" '
                f'style="width: {width}%"/>'
            )

        return IMAGE_REF.sub(picture, FOOTNOTE_REF.sub(link, escape(text)))

    # A section that opens with its own headings (a title page) needs no h1.
    starts_with_heading = bool(chapter.paragraphs) and (
        chapter.paragraphs[0].kind == ParagraphKind.HEADING
    )
    def title(c: Chapter) -> str:
        """A chapter's heading as printed (italics kept), else its plain title."""
        return inline(c.heading) if c.heading else escape(c.title)

    parts = [f'<h1 class="part">{title(c)}</h1>' for c in above or []]
    if not (starts_with_heading or continued):
        parts.append(f"<h1>{title(chapter)}</h1>")
    in_quote = False
    box = 0
    for paragraph, after in zip(chapter.paragraphs, [*chapter.paragraphs[1:], None]):
        if paragraph.box != box:
            if in_quote:
                parts.append("</blockquote>")
                in_quote = False
            if box:
                parts.append("</aside>")
            if paragraph.box:
                parts.append('<aside class="box">')
            box = paragraph.box
        if paragraph.kind.quoted != in_quote:
            in_quote = paragraph.kind.quoted
            parts.append('<blockquote class="epigraph">' if in_quote else "</blockquote>")
        match paragraph.kind:
            case ParagraphKind.QUOTE:
                parts.append(f"<p>{inline(paragraph.text)}</p>")
            case ParagraphKind.VERSE:
                lines = "<br/>".join(inline(ln) for ln in paragraph.text.split("\n"))
                parts.append(f'<p class="verse">{lines}</p>')
            case ParagraphKind.POEM:
                lines = "<br/>".join(inline(ln) for ln in paragraph.text.split("\n"))
                parts.append(f'<p class="poem">{lines}</p>')
            case ParagraphKind.ATTRIBUTION:
                parts.append(f'<p class="attribution">{inline(paragraph.text)}</p>')
            case ParagraphKind.SCENE_BREAK:
                if not (terms >= MIN_TERMS and after is not None and _TERM.fullmatch(after.text)):
                    parts.append("<hr/>")  # not the space before a new word
            case ParagraphKind.HEADING:
                # Headings are bold by CSS; PDF bold on them would double up.
                # Italics stay: a book's title inside a heading, say.
                parts.append(f"<h2>{inline(without_bold(paragraph.text))}</h2>")
            case ParagraphKind.IMAGE:
                width = round(100 * (scales or {}).get(paragraph.text, 1.0))
                parts.append(
                    f'<figure class="image"><img src="{escape(paragraph.text)}" alt="" '
                    f'style="width: {width}%"/></figure>'
                )
            case ParagraphKind.SPEECH:
                lines = "<br/>".join(inline(_italic_parens(ln)) for ln in paragraph.text.split("\n"))
                parts.append(f'<p class="speech">{lines}</p>')
            case ParagraphKind.STAGE:
                parts.append(f'<p class="stage">{inline(paragraph.text)}</p>')
            case ParagraphKind.CAPTION:
                parts.append(f'<p class="caption">{inline(paragraph.text)}</p>')
            case ParagraphKind.TABLE:
                rows = "".join(
                    "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row.split("\t")) + "</tr>"
                    for row in paragraph.text.split("\n")
                )
                parts.append(f"<table>{rows}</table>")
            case ParagraphKind.TEXT:
                bare = plain(paragraph.text).strip()
                # A formula set out on its own line; not an exercise's: "4.47. 1)".
                alone = FORMULA.search(bare) and not re.search(r"[^\W\d]", bare) and not _NUMBERED.match(bare)
                maths = _is_maths(bare) or FORMULA.search(bare) and _NUMBERED.match(bare)
                text = _EXERCISE.sub(r"\1 ", paragraph.text)
                named = ["formula"] if alone else ["maths"] if maths else []
                if _EXERCISE.match(paragraph.text):
                    named.append("exercise")
                if terms >= MIN_TERMS and _TERM.fullmatch(paragraph.text):
                    named.append("term")
                elif entries and _ENTRY.match(paragraph.text):
                    named.append("entry")
                opening = f'<p class="{" ".join(named)}">' if named else "<p>"
                parts.append(f"{opening}{inline(text)}</p>")
    if in_quote:
        parts.append("</blockquote>")
    if box:
        parts.append("</aside>")
    return "\n".join(parts)
