"""Runs the stages in order. Pure: bytes in, bytes + notes out."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from . import bookmarks as bookmarks_
from . import (
    chapters,
    clean,
    contents,
    dictionary,
    epub,
    extract,
    footnotes,
    formulas as formulas_,
    legacy,
    loose,
    metadata,
    paragraphs,
    regions,
    shapes as shapes_,
    spacing,
    titlepage,
    typography as typography_,
)
from . import images as images_
from . import review as review_
from .metadata import Metadata
from .messages import note
from .models import (
    FORMULA,
    IMAGE_REF,
    Bookmark,
    Box,
    Chapter,
    Crop,
    Footnote,
    Formula,
    Note,
    NoteKind,
    PageImage,
    PageShapes,
    Paragraph,
    ParagraphKind,
    RawLine,
    plain,
    read_out,
)


@dataclass(slots=True)
class Result:
    epub: bytes
    notes: list[Note]
    # What went into the EPUB, for inspection (scripts/check_samples.py).
    chapters: list[Chapter]
    metadata: Metadata
    formulas: list[Formula] = field(default_factory=list)


def convert(
    pdf_bytes: bytes,
    *,
    title: str | None = None,
    author: str | None = None,
    meta: Metadata | None = None,
    filename: str = "",
    cover_page: int | None = 0,
    images: bool = True,
    title_page: bool = True,
    typography: bool = True,
) -> Result:
    """Convert a PDF to EPUB. `cover_page=None` means no cover.

    `title`/`author` are shortcuts for the same fields of `meta`. Missing
    metadata is taken from the title page or `filename` (a file stem like
    "Author - Title").
    """
    pages = extract.page_count(pdf_bytes)
    if cover_page is not None and not 0 <= cover_page < pages:
        raise extract.PdfError(f"cover page {cover_page + 1} is past the end: the PDF has {pages} pages")
    fixed: Counter[str] = Counter()
    old = extract.old_fonts(pdf_bytes)
    lines = extract.extract_lines(pdf_bytes, fixed=fixed, old=old)
    if _text_chars(lines) < MIN_CHARS_PER_PAGE * pages:
        raise extract.PdfError(
            "the PDF has (almost) no text: probably scanned page images, which need OCR first"
        )
    if cover_page is not None and _is_cover(lines, cover_page):
        # A cover's text (title, author, publisher) is in the picture; a
        # first page that starts the book keeps its text and is still shown.
        lines = [line for line in lines if line.page != cover_page]
    shapes = _shapes(pdf_bytes, lines, old) if images else None
    if shapes is not None and cover_page is not None:
        shapes.pop(cover_page, None)
    pictures = extract.extract_images(pdf_bytes) if images and shapes is None else []
    formulas: list[Formula] = []
    spots: dict[int, list[Box]] = {}
    if images and _has_formulas(pdf_bytes, lines, old):
        kept = {line.page for line in lines}
        figures: dict[int, list[Box]] = {}
        if shapes is None:  # graphs and tables with formulas in them, as pictures
            extract.extract_lines(pdf_bytes, old=old, found=formulas)
            for p, s in extract.page_shapes(pdf_bytes, lines, old=old).items():
                own = [f.box for f in formulas if f.page == p]  # not a figure: a formula's strokes
                drawings = [b for b in s.pictures if not _mostly(b, own)]
                figures[p] = [*drawings, *(g.box for g in s.grids)] if p in kept else []
            small = extract.small_figures(pdf_bytes, [ln for ln in lines if ln.page in kept], figures)
            for p, found in small.items():
                figures[p] += found
            formulas = []
            whole = extract.extract_lines(pdf_bytes, old=old, found=formulas, skip=figures)
            spots = _spots(pdf_bytes, whole, figures, kept, formulas)
            for p, found in spots.items():
                figures[p] += found
            formulas = []
            pictures = [
                *(i for i in pictures if not any(shapes_.inside(i.box, b) > 0.5 for b in figures.get(i.page, []))),
                *extract.crop_pictures(pdf_bytes, [(p, b) for p, bs in figures.items() for b in bs]),
            ]
            pictures = [replace(i, needed=i.box in (*spots.get(i.page, ()), *small.get(i.page, ()))) for i in pictures if i.data]
        lines = extract.extract_lines(
            pdf_bytes, old=old, found=formulas, wide=shapes is None, skip=figures
        )
        lines = [line for line in lines if line.page in kept]
        formulas = extract.crop_formulas(pdf_bytes, formulas)
    if shapes is not None:
        known = {p: [*s.pictures, *(g.box for g in s.grids)] for p, s in shapes.items()}
        spots = _spots(pdf_bytes, lines, known, set(shapes), formulas)
        for p, found in spots.items():
            shapes[p] = replace(shapes[p], pictures=(*shapes[p].pictures, *found))
        on: defaultdict[int, list[RawLine]] = defaultdict(list)
        for line in lines:
            on[line.page].append(line)
        for p, s in shapes.items():
            shapes[p] = replace(s, pictures=tuple(loose.with_labels(b, on[p]) for b in s.pictures))
    result = convert_lines(
        lines,
        title=title,
        author=author,
        meta=meta,
        filename=filename,
        pdf_author=extract.pdf_author(pdf_bytes),
        bookmarks=extract.pdf_bookmarks(pdf_bytes),
        title_page=title_page,
        typography=typography,
        # The cover page is already the cover.
        images=[img for img in pictures if img.page != cover_page],
        formulas=formulas,
        shapes=shapes,
        crop=lambda boxes: extract.crop_pictures(pdf_bytes, boxes),
        cover_jpeg=(
            extract.render_page_jpeg(pdf_bytes, cover_page)
            if cover_page is not None
            else None
        ),
    )
    result.notes += [
        note(p, NoteKind.IMAGE, "image.spot", count=len(found)) for p, found in sorted(spots.items())
    ]
    if old.tables:
        result.notes.insert(0, note(0, NoteKind.OTHER, "legacy.fonts", ", ".join(old.tables)))
    if old.unknown:
        names = ", ".join(old.unknown)
        result.notes.insert(0, note(0, NoteKind.OTHER, "legacy.unknown", names, fonts=names))
    for font, n in fixed.items():
        result.notes.insert(0, note(0, NoteKind.OTHER, "text.font_table", font, n=n))
    return result


# Pages looked at to tell whether a book is laid out in regions.
SAMPLE_PAGES = 40


def _spots(
    pdf_bytes: bytes, lines: list[RawLine], taken: dict[int, list[Box]], pages: set[int],
    formulas: list[Formula],
) -> dict[int, list[Box]]:
    lines, _ = clean.remove_page_furniture([ln for ln in lines if ln.page in pages])
    return extract.loose_spots(pdf_bytes, lines, taken, formulas)


def _mostly(box: Box, formulas: list[Box]) -> bool:
    """Whether formulas fill most of a box."""
    inside = sum(shapes_.area(shapes_.overlap(f, box)) for f in formulas)
    return inside > 0.4 * shapes_.area(box)


def _without_gaps(paras: list[Paragraph]) -> list[Paragraph]:
    """Without scene breaks beside a formula: a tall one needs the room."""
    def formula(k: int) -> bool:
        return 0 <= k < len(paras) and FORMULA.search(paras[k].text) is not None

    return [
        p for k, p in enumerate(paras)
        if p.kind != ParagraphKind.SCENE_BREAK or not (formula(k - 1) or formula(k + 1))
    ]


def _has_formulas(pdf_bytes: bytes, lines: list[RawLine], old: legacy.OldFonts) -> bool:
    pages = sorted({ln.page for ln in lines})
    sample = pages[:: max(1, len(pages) // SAMPLE_PAGES)]
    return extract.count_formulas(pdf_bytes, old, sample) >= formulas_.ENOUGH * max(1, len(sample))


def _shapes(
    pdf_bytes: bytes, lines: list[RawLine], old: legacy.OldFonts
) -> dict[int, PageShapes] | None:
    """What every page draws, for a book whose pages are laid out in columns
    and boxes (regions.py); None for a book of plain text."""
    pages = sorted({ln.page for ln in lines})
    sample = pages[:: max(1, len(pages) // SAMPLE_PAGES)]
    if not regions.laid_out(lines, extract.page_shapes(pdf_bytes, lines, sample, old)):
        return None
    return extract.page_shapes(pdf_bytes, lines, old=old)


# Fewer characters per page than this on average: there's no text to convert.
# A picture book still has a sentence or two per page.
MIN_CHARS_PER_PAGE = 10


def _text_chars(lines: list[RawLine]) -> int:
    return sum(len(ln.text.strip()) for ln in lines)


def review(result: Result, pdf_bytes: bytes | None = None, lang: str = "ka") -> str:
    """The review page for a converted book (review.py), with PDF crops when
    the PDF is given."""
    looks = review_.looks(result.notes)
    crops: list[Crop | None] = (
        extract.review_crops(pdf_bytes, looks) if pdf_bytes else [None] * len(looks)
    )
    return review_.render(result.notes, crops, result.chapters, result.metadata, lang)


# What PyMuPDF puts for a glyph the PDF gives no Unicode for.
UNMAPPED = "\ufffd"


def _unmapped(lines: list[RawLine]) -> list[Note]:
    """One note for glyphs without a Unicode mapping: text that came out garbled."""
    hits = [ln for ln in lines if UNMAPPED in ln.text]
    if not hits:
        return []
    pages = sorted({ln.page for ln in hits})
    sample = ", ".join(str(p + 1) for p in pages[:10]) + (" …" if len(pages) > 10 else "")
    return [
        note(
            hits[0].page,
            NoteKind.OTHER,
            "text.unmapped",
            plain(hits[0].text).strip()[:60],
            n=sum(ln.text.count(UNMAPPED) for ln in hits),
            pages=len(pages),
            sample=sample,
        )
    ]


# A page with more text than this is part of the book, not just a cover.
COVER_MAX_CHARS = 400


def _text_width(lines: list[RawLine]) -> float:
    """From where most lines start to where the longest end."""
    if not lines:
        return 0.0
    x0s, x1s = sorted(ln.x0 for ln in lines), sorted(ln.x1 for ln in lines)
    return x1s[int(0.95 * (len(x1s) - 1))] - x0s[int(0.05 * (len(x0s) - 1))]


def _is_cover(lines: list[RawLine], page: int) -> bool:
    return _text_chars([ln for ln in lines if ln.page == page]) <= COVER_MAX_CHARS


def convert_lines(
    lines: list[RawLine],
    *,
    title: str | None = None,
    author: str | None = None,
    meta: Metadata | None = None,
    filename: str = "",
    pdf_author: str | None = None,
    cover_jpeg: bytes | None = None,
    images: list[PageImage] | None = None,
    bookmarks: list[Bookmark] | None = None,
    title_page: bool = True,
    typography: bool = True,
    formulas: list[Formula] | None = None,
    shapes: dict[int, PageShapes] | None = None,
    crop: Callable[[list[tuple[int, Box]]], list[PageImage]] | None = None,
) -> Result:
    """Everything after extraction. Usable with lines loaded from JSON.

    `title_page` makes a title page from the metadata and drops the PDF's;
    `formulas` are those the lines hold a character for (formulas.py).
    `typography` fixes typing leftovers in punctuation (typography.py).
    With `shapes` the pages are read by regions (regions.py), and `crop` cuts
    pictures out of them.
    """
    given = replace(meta) if meta else Metadata()  # the caller's stays as it was
    # File names like "წიგნი .pdf" leave stray spaces (EPUBCheck NCX-004).
    given.title = (title or given.title or "").strip() or None
    given.author = (author or given.author or "").strip() or None
    notes: list[Note] = []

    notes += _unmapped(lines)
    lines, n = spacing.join_spaced_lines(lines)
    notes += n
    lines, n = clean.remove_page_furniture(lines)
    notes += n
    info, n = metadata.resolve(lines, given, filename, pdf_author)
    notes += n
    title = info.title or "Untitled"
    fns: list[Footnote] = []
    if shapes is None:  # an exercise's number in a badge looks like a footnote's
        lines, fns, n = footnotes.extract_footnotes(lines)
        notes += n
    pictures, n = images_.select(images or [], lines)
    notes += n
    lines, spots = images_.close_gaps(lines, pictures)
    marks, n = bookmarks_.chapter_bookmarks(bookmarks or [], info.title)
    notes += n
    chapter_lines, n = bookmarks_.find_title_lines(lines, marks)
    notes += n
    listed: dict[tuple[int, str], int] | None = None  # chapters named by the printed contents
    if not chapter_lines:
        printed, n = contents.use(lines)
        notes += n
        if printed is not None:
            lines, chapter_lines = printed.lines, printed.titles
        deepest = max((m.level for m in chapter_lines.values()), default=0)
        letters, n = dictionary.letter_lines(lines, deepest + 1)
        notes += n
        chapter_lines = {**letters, **chapter_lines}
        if printed is not None:
            listed = {(m.page, bookmarks_.norm(m.title)): m.level for m in chapter_lines.values()}
    if shapes is not None:
        built = regions.build(lines, shapes, chapter_lines)
        paras, notes = built.paragraphs, notes + built.notes
        paras, pictures = regions.with_pictures(
            paras, crop(built.pictures) if crop else [], _text_width(lines)
        )
    else:
        paras, n = paragraphs.build_paragraphs(
            lines, chapter_lines, whole_titles=listed is not None
        )
        notes += n
    if formulas:
        paras = _without_gaps(paras)
    if spots and shapes is None:
        layout = paragraphs.Layout.of([ln for ln in lines if ln.text.strip()])
        paras, pictures, n = images_.place(paras, spots, layout.right - layout.left)
        notes += n
    if typography:
        paras, fns, n = typography_.fix(paras, fns)
        notes += n
    chaps, n = chapters.split_chapters(
        paras,
        default_title=title,
        footnotes=fns,
        bookmark_levels={  # titles found in the text, merged where split
            **{m.title: m.level for m in chapter_lines.values()},
            **{lines[i].text: m.level for i, m in chapter_lines.items()},
        },
        listed=listed,
    )
    notes += n
    if title_page:
        chaps, n = titlepage.drop_pdf_title_page(chaps, info)
        notes += n
    used = {p.text for ch in chaps for p in ch.paragraphs if p.kind == ParagraphKind.IMAGE}
    floated = {int(k) for ch in chaps for p in ch.paragraphs for k in IMAGE_REF.findall(p.text)}
    used |= {img.name for img in pictures if img.key in floated}

    if formulas:
        for ch in chaps:
            if FORMULA.search(ch.title):
                ch.heading = ch.heading or ch.title
                ch.title = " ".join(read_out(ch.title, formulas).split())
    book = epub.build_epub(
        chaps,
        title=title,
        meta=info,
        cover_jpeg=cover_jpeg,
        images=[img for img in pictures if img.name in used],
        title_page=title_page,
        formulas=formulas,
    )
    if formulas:
        notes = [replace(n, context=read_out(n.context, formulas)) for n in notes]
        notes.insert(0, note(formulas[0].page, NoteKind.OTHER, "formulas", "", n=len(formulas)))
    return Result(epub=book, notes=notes, chapters=chaps, metadata=info, formulas=formulas or [])
