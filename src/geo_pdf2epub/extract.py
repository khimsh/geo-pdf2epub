"""PDF -> RawLines. The only module that imports PyMuPDF."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from typing import Any

import pymupdf

from . import legacy
from .models import (
    BOLD_OFF,
    BOLD_ON,
    ITALIC_OFF,
    ITALIC_ON,
    Bookmark,
    Crop,
    Look,
    PageImage,
    RawLine,
    plain,
)

# PyMuPDF span flag bits
_FLAG_ITALIC = 1 << 1
_FLAG_BOLD = 1 << 4
# Font name parts that mean a style, for fonts whose flags don't say so.
_BOLD_NAMES = ("bold", "black", "heavy", "semibold", "demibold")
_ITALIC_NAMES = ("italic", "oblique", "kursiv")
# Synthetic italic: a regular font slanted by the text matrix (Word does this
# for fonts without an italic, e.g. "1 0 0.3333 1 x y Tm"). Fonts and flags
# don't show it, but each glyph's box leans left of its origin by about
# slant × descender × size. Upright text measures 0, typical slants 0.2-0.33.
_MIN_SLANT = 0.15
# Widely justified lines can come out of PyMuPDF as several pieces on one
# baseline ("გასკდნენ," | "გაფრინდნენ" | ...). Pieces closer than this many
# font sizes are rejoined; wider gaps are kept apart (e.g. columns).
_MAX_WORD_GAP = 2.5

# PDFs often map glyphs to odd code points: a plain space comes out as a
# no-break space, a plain hyphen as a soft hyphen (U+00AD), even mid-word.
# Normalize so later stages only ever see " " and "-". Dashes (– —) are kept.
_NORMALIZE = str.maketrans(
    {
        " ": " ",  # no-break space
        " ": " ",  # figure space
        " ": " ",  # narrow no-break space
        "­": "-",  # soft hyphen
        "‐": "-",  # hyphen
        "‑": "-",  # non-breaking hyphen
        "​": None,  # zero-width space
        "﻿": None,  # zero-width no-break space / BOM
    }
)


def normalize_text(text: str) -> str:
    return text.translate(_NORMALIZE)


class PdfError(Exception):
    """A PDF that can't be converted; the message says why, for the user."""


def open_pdf(pdf_bytes: bytes) -> pymupdf.Document:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:  # MuPDF's errors aren't RuntimeErrors
        raise PdfError("not a PDF, or the file is damaged") from exc
    if doc.needs_pass:
        doc.close()
        raise PdfError("the PDF is password-protected; remove the password first")
    return doc


def page_count(pdf_bytes: bytes) -> int:
    with open_pdf(pdf_bytes) as doc:
        return int(doc.page_count)


def extract_lines(
    pdf_bytes: bytes, pages: list[int] | None = None, fixed: Counter[str] | None = None
) -> list[RawLine]:
    """Return every text line in reading order (page, then top to bottom).

    `pages` limits extraction to those 0-based page indexes. Letters read
    from a font's own table instead of the PDF's broken one (GlyphFixer)
    are counted per font in `fixed`.
    """
    lines: list[RawLine] = []
    with open_pdf(pdf_bytes) as doc:
        fixer = GlyphFixer(doc)
        indexes = pages if pages is not None else range(doc.page_count)
        for index in indexes:
            page = doc[index]
            lines.extend(_page_lines(page, index, fixer.page(page)))
        if fixed is not None:
            fixed.update(fixer.fixed)
    return lines


# Georgian letters (Mkhedruli) a font's own table is checked for.
_MKHEDRULI = range(0x10D0, 0x10F1)
# A font whose own table agrees with the PDF on this many Georgian
# letters of a page is trusted from then on, and not traced again.
_TRUST_AFTER = 50

# A letter's position on the page, to match glyph traces with "rawdict".
Origin = tuple[float, float]


def _font_key(name: str) -> str:
    """A font name as both listings agree on: ".SF Georgian Regular" in the
    font list is ".SFGeorgian-Regular" in a glyph trace."""
    return re.sub(r"[^a-z0-9]", "", name.split("+", 1)[-1].lower())


def _origin(x: float, y: float) -> Origin:
    return (round(x, 1), round(y, 1))


class GlyphFixer:
    """Georgian letters as the font draws them, where the PDF says otherwise.

    A PDF tells which letter each glyph is in its ToUnicode table, and some
    tools write it wrong: in a Shantaram PDF set in BPG Glaho, 12 letters
    are shifted ("სამხრეთ" comes out "რამცრეთ"; ს and რ both read "რ"). The
    font file inside the PDF has its own table, glyph -> letter, which is
    right. Where the two disagree and both are Mkhedruli letters, the
    font's letter is used. Pre-Unicode fonts (AcadNusx...) have no
    Georgian in their own table, so they're left to legacy.py.

    A font is checked on the first page it draws enough Georgian on; if it
    agrees there, its pages aren't traced again.
    """

    def __init__(self, doc: pymupdf.Document) -> None:
        self.doc = doc
        self.letters: dict[int, dict[int, str]] = {}  # font xref -> glyph -> letter
        self.trusted: set[str] = set()  # font names that agreed
        self.fixed: Counter[str] = Counter()  # font name -> letters fixed

    def _letters(self, xref: int) -> dict[int, str]:
        if xref not in self.letters:
            table: dict[int, str] = {}
            try:
                buffer = self.doc.extract_font(xref)[3]
                font = pymupdf.Font(fontbuffer=buffer) if buffer else None
            except Exception:  # MuPDF's errors aren't RuntimeErrors
                font = None
            for cp in _MKHEDRULI if font else ():
                if glyph := font.has_glyph(cp):  # type: ignore[union-attr]
                    table.setdefault(glyph, chr(cp))
            self.letters[xref] = table
        return self.letters[xref]

    def page(self, page: pymupdf.Page) -> dict[Origin, str]:
        """Letter fixes for one page, by position; empty when nothing's wrong."""
        tables: dict[str, dict[int, str]] = {}
        for xref, *_, basefont, _name, _enc in page.get_fonts():
            name = _font_key(basefont)
            table = self._letters(xref)
            if not table or name in self.trusted:
                continue
            if name in tables and tables[name] != table:
                tables[name] = {}  # two subsets of one name: can't tell them apart
            else:
                tables.setdefault(name, table)
        tables = {n: t for n, t in tables.items() if t}
        if not tables:
            return {}
        fixes: dict[Origin, str] = {}
        agreed: Counter[str] = Counter()
        wrong: set[str] = set()
        for span in page.get_texttrace():
            name = _font_key(span["font"])
            own = tables.get(name)
            if own is None:
                continue
            for code, glyph, (x, y), _ in span["chars"]:
                shown, drawn = chr(code), own.get(glyph)
                if drawn is None or not 0x10D0 <= code < 0x10F1:
                    continue
                if shown == drawn:
                    agreed[name] += 1
                else:
                    fixes[_origin(x, y)] = drawn
                    self.fixed[span["font"]] += 1
                    wrong.add(name)
        self.trusted |= {n for n, k in agreed.items() if k >= _TRUST_AFTER and n not in wrong}
        return fixes


def _page_lines(
    page: pymupdf.Page, index: int, fixes: dict[Origin, str] | None = None
) -> list[RawLine]:
    # "rawdict" has per-character boxes, needed to see slanted (fake italic) text.
    data: dict[str, Any] = page.get_text("rawdict", sort=True)
    result: list[RawLine] = []
    for block in data["blocks"]:
        if block.get("type") != 0:  # 0 = text, 1 = image
            continue
        for line in block["lines"]:
            upright = tuple(line["dir"]) == (1.0, 0.0)
            spans = [
                part for s in line["spans"] for part in split_slanted(s, upright, fixes or {})
            ]
            raw = _make_line({"bbox": line["bbox"], "spans": spans}, index)
            if raw is not None:
                result.append(raw)
    return merge_split_lines(drop_overprints(result))


# Lines this close (points) with the same text are one line printed twice.
_OVERPRINT = 1.5


def drop_overprints(lines: list[RawLine]) -> list[RawLine]:
    """One line for text printed several times on the same spot.

    Old typesetting faked bold by printing a line again slightly offset
    ("„შვიდი მნათობი“" five times over). The copies are dropped and the
    line is marked bold.
    """
    out: list[RawLine] = []
    for line in lines:
        twin = next(
            (
                k
                for k in range(len(out) - 1, max(-1, len(out) - 8), -1)
                if plain(out[k].text) == plain(line.text)
                and abs(out[k].y0 - line.y0) <= _OVERPRINT
                and abs(out[k].x0 - line.x0) <= _OVERPRINT
            ),
            None,
        )
        if twin is None:
            out.append(line)
        elif not out[twin].bold:
            out[twin] = replace(out[twin], text=f"{BOLD_ON}{out[twin].text}{BOLD_OFF}", bold=True)
    return out


def merge_split_lines(lines: list[RawLine]) -> list[RawLine]:
    """Rejoin consecutive pieces of one visual line (same baseline, side by side)."""
    out: list[RawLine] = []
    for line in lines:
        prev = out[-1] if out else None
        if (
            prev is not None
            and prev.page == line.page
            and abs(prev.y0 - line.y0) < 0.5 * min(prev.height, line.height)
            and prev.x1 - 1 <= line.x0 <= prev.x1 + _MAX_WORD_GAP * prev.font_size
        ):
            out[-1] = _merge(prev, line)
        else:
            out.append(line)
    return out


def _merge(a: RawLine, b: RawLine) -> RawLine:
    main = a if len(a.text.strip()) >= len(b.text.strip()) else b
    gap = b.x0 - a.x1
    sep = " " if gap > 0.15 * a.font_size and not a.text.endswith(" ") else ""
    return RawLine(
        page=a.page,
        text=a.text.rstrip() + sep + b.text.lstrip() if sep else a.text + b.text,
        x0=a.x0,
        y0=min(a.y0, b.y0),
        x1=b.x1,
        y1=max(a.y1, b.y1),
        font_size=main.font_size,
        font=main.font,
        bold=main.bold,
        italic=main.italic,
    )


def char_slant(char: dict[str, Any], span: dict[str, Any]) -> float:
    """How far a glyph leans: 0 for upright text, ~0.33 for Word's fake italic."""
    depth = -span["descender"] * span["size"]
    if depth <= 0:
        return 0.0
    return float((char["origin"][0] - char["bbox"][0]) / depth)


def split_slanted(
    span: dict[str, Any], upright: bool = True, fixes: dict[Origin, str] | None = None
) -> list[dict[str, Any]]:
    """Turn a rawdict span into "dict"-style spans, split where slant changes.

    Each part gets "text" and a "slanted" flag; spaces join the run they're in.
    `fixes` are letters by position from GlyphFixer.
    """
    parts: list[dict[str, Any]] = []
    table = legacy.table_for(span["font"]) or {}  # pre-Unicode Georgian font
    for char in span["chars"]:
        c: str = table.get(char["c"], char["c"])
        if fixes:
            c = fixes.get(_origin(*char["origin"]), c)
        slanted = upright and not c.isspace() and char_slant(char, span) >= _MIN_SLANT
        if parts and (c.isspace() or parts[-1]["slanted"] == slanted):
            parts[-1]["text"] += c
        else:
            parts.append({**span, "text": c, "slanted": slanted, "chars": None})
    return parts


def span_style(span: dict[str, Any]) -> tuple[bool, bool]:
    """(bold, italic) of a span, from its flags, its font name or its slant."""
    name = span["font"].lower()
    bold = bool(span["flags"] & _FLAG_BOLD) or any(n in name for n in _BOLD_NAMES)
    italic = (
        bool(span["flags"] & _FLAG_ITALIC)
        or any(n in name for n in _ITALIC_NAMES)
        or bool(span.get("slanted"))
    )
    return bold, italic


def styled_text(spans: list[dict[str, Any]]) -> str:
    """Join span texts, marking bold/italic runs with style markers.

    Whitespace stays outside a run ("სიტყვა <b>Märklin</b>-ის"), and every
    run is closed at the end of the line, so each line is self-contained.
    """
    out: list[str] = []
    bold = italic = False
    pending = ""  # whitespace between runs, placed after closing markers
    for span in spans:
        text: str = span["text"]
        core = text.strip()
        if not core:
            pending += text
            continue
        lead, trail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()) :]
        want_bold, want_italic = span_style(span)
        if italic and not want_italic:
            out.append(ITALIC_OFF)
        if bold and not want_bold:
            out.append(BOLD_OFF)
        out.append(pending + lead)
        if want_bold and not bold:
            out.append(BOLD_ON)
        if want_italic and not italic:
            out.append(ITALIC_ON)
        out.append(core)
        bold, italic, pending = want_bold, want_italic, trail
    if italic:
        out.append(ITALIC_OFF)
    if bold:
        out.append(BOLD_OFF)
    out.append(pending)
    return "".join(out)


def _make_line(line: dict[str, Any], page: int) -> RawLine | None:
    spans = [s for s in line["spans"] if s["text"]]
    # "�" in the text means a glyph had no Unicode mapping in the PDF;
    # it is kept so it is visible, and pipeline.py reports it.
    text = normalize_text(styled_text(spans))
    if not text.strip():
        return None

    # The "main" span is the one with the most characters; a line with a
    # single italic word should still count as a regular line.
    main = max(spans, key=lambda s: len(s["text"].strip()))
    main_bold, main_italic = span_style(main)
    chars_by_size: Counter[float] = Counter()
    for s in spans:
        chars_by_size[round(s["size"], 1)] += len(s["text"])

    x0, y0, x1, y1 = line["bbox"]
    return RawLine(
        page=page,
        text=text,
        x0=round(x0, 1),
        y0=round(y0, 1),
        x1=round(x1, 1),
        y1=round(y1, 1),
        font_size=chars_by_size.most_common(1)[0][0],
        font=main["font"],
        bold=main_bold,
        italic=main_italic,
    )


# Keys for inline images, past any real xref.
_INLINE_KEY = 1_000_000


def extract_images(pdf_bytes: bytes) -> list[PageImage]:
    """Every picture placement in the PDF, in page order, top to bottom.

    Choosing which ones belong in the book is images.py's job.
    """
    found: list[PageImage] = []
    data: dict[int, tuple[bytes, str] | None] = {}  # xref -> encoded picture
    with open_pdf(pdf_bytes) as doc:
        for index, page in enumerate(doc):
            infos = sorted(page.get_image_info(xrefs=True), key=lambda i: i["bbox"][1])
            for info in infos:
                box = pymupdf.Rect(info["bbox"]) & page.rect
                if box.is_empty:
                    continue
                xref = info["xref"]
                if xref:
                    if xref not in data:
                        data[xref] = _image_bytes(doc, xref)
                    encoded, key = data[xref], xref
                else:  # an inline image has no xref: render its area
                    pix = page.get_pixmap(clip=box, dpi=150)
                    encoded, key = (pix.tobytes("png"), "png"), _INLINE_KEY + len(found)
                if encoded is None:
                    continue
                found.append(
                    PageImage(
                        page=index,
                        x0=box.x0,
                        y0=box.y0,
                        x1=box.x1,
                        y1=box.y1,
                        key=key,
                        data=encoded[0],
                        ext=encoded[1],
                    )
                )
    return found


def _image_bytes(doc: pymupdf.Document, xref: int) -> tuple[bytes, str] | None:
    """A picture as JPEG or PNG bytes, e-reader safe.

    JPEGs and PNGs in RGB or grey are kept as they are (no quality loss).
    Others are re-encoded: CMYK to RGB, a soft mask (transparency) added as
    PNG alpha, other formats (JPEG 2000, JBIG2...) to JPEG or PNG.
    """
    try:
        info = doc.extract_image(xref) or {}
        smask = info.get("smask") or 0
        if not smask and info.get("ext") in ("jpeg", "png") and info.get("colorspace") in (1, 3):
            return info["image"], "jpg" if info["ext"] == "jpeg" else "png"
        pix = pymupdf.Pixmap(doc, xref)
        if pix.colorspace and pix.colorspace.n not in (1, 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        if smask and not pix.alpha:  # newer PyMuPDF applies the mask itself
            pix = pymupdf.Pixmap(pix, pymupdf.Pixmap(doc, smask))
        if pix.alpha:
            return pix.tobytes("png"), "png"
        return pix.tobytes("jpeg", jpg_quality=90), "jpg"
    except Exception:  # MuPDF's errors aren't RuntimeErrors
        return None  # damaged or unsupported picture: leave it out


def legacy_fonts(pdf_bytes: bytes) -> list[str]:
    """Names of pre-Unicode Georgian fonts used in the PDF (see legacy.py)."""
    names: set[str] = set()
    with open_pdf(pdf_bytes) as doc:
        for page in doc:
            for font in page.get_fonts():
                name = font[3].split("+", 1)[-1]
                if legacy.table_for(name):
                    names.add(name)
    return sorted(names)


def pdf_bookmarks(pdf_bytes: bytes) -> list[Bookmark]:
    """The PDF's outline, in order; entries that point nowhere are left out."""
    with open_pdf(pdf_bytes) as doc:
        return [
            Bookmark(level=level, title=normalize_text(title).strip(), page=page - 1)
            for level, title, page in doc.get_toc(simple=True)
            if page >= 1
        ]


def pdf_author(pdf_bytes: bytes) -> str | None:
    """The PDF's Author field (in digitized books: who made the file)."""
    with open_pdf(pdf_bytes) as doc:
        value = (doc.metadata or {}).get("author") or ""
        return normalize_text(value).strip() or None


# Around a highlight, this much of the page is shown above and below
# (points): three or four lines of context.
CROP_MARGIN = 50.0
# Crops are rendered at this zoom (1.6 = 115 dpi): sharp on screen, and a
# book with 150 notes stays a few MB.
CROP_ZOOM = 1.6
# Pages whose text wasn't found are shown whole, at this zoom.
PAGE_ZOOM = 1.1


def review_crops(pdf_bytes: bytes, looks: list[Look | None]) -> list[Crop | None]:
    """For each Look, a picture of the PDF lines it's about, highlighted.

    Text is searched as printed, hyphens and all (no dehyphenation), so
    "და-" is found at the end of its line. A Look whose text isn't on its
    page gets the whole page, unmarked; None gets None.
    """
    crops: list[Crop | None] = []
    with open_pdf(pdf_bytes) as doc:
        for look in looks:
            if look is None or not 0 <= look.page < doc.page_count:
                crops.append(None)
                continue
            crops.append(_crop(doc[look.page], look))
    return crops


def _crop(page: pymupdf.Page, look: Look) -> Crop:
    hits: list[pymupdf.Rect] = []
    # The anchor as printed; without its line-end hyphen (set in another
    # font, it may not be found together with the letters); else the
    # near text on its own.
    for term in dict.fromkeys((look.anchor, look.anchor.rstrip("-"), look.near)):
        if term.strip() and (hits := page.search_for(term, flags=0)):
            break
    marks: list[pymupdf.Rect] = []
    if hits:
        near = page.search_for(look.near, flags=0) if look.near.strip() else []
        # "ნელ" is also the start of "ნელა": the anchor is another word.
        hits = [h for h in hits if not any(h.intersects(n) for n in near)] or hits

        def gap(hit: pymupdf.Rect, n: pymupdf.Rect) -> float:
            """How far `n` is from `hit`; a line below at least, when `below`."""
            if look.below and n.y0 < hit.y0 + hit.height / 2:
                return float("inf")
            return abs(n.y0 - hit.y0)

        def distance(hit: pymupdf.Rect) -> float:
            return min((gap(hit, n) for n in near), default=float("inf"))

        best = min(hits, key=distance) if near else hits[0]
        marks = [best]
        if near:
            closest = min(near, key=lambda n: gap(best, n))
            if gap(best, closest) <= 3 * best.height and closest != best:
                marks.append(closest)
    if not marks:
        pix = page.get_pixmap(matrix=pymupdf.Matrix(PAGE_ZOOM, PAGE_ZOOM))
        missed = bool(look.anchor.strip())
        return Crop(jpeg=bytes(pix.tobytes("jpeg", jpg_quality=60)), missed=missed)
    top = max(page.rect.y0, min(m.y0 for m in marks) - CROP_MARGIN)
    bottom = min(page.rect.y1, max(m.y1 for m in marks) + CROP_MARGIN)
    clip = pymupdf.Rect(page.rect.x0, top, page.rect.x1, bottom)
    # Grey: a crop is about text, and grey JPEGs are a third the size.
    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(CROP_ZOOM, CROP_ZOOM), clip=clip, colorspace=pymupdf.csGRAY
    )
    boxes = tuple(
        (
            (m.x0 - clip.x0) / clip.width,
            (m.y0 - clip.y0) / clip.height,
            (m.x1 - clip.x0) / clip.width,
            (m.y1 - clip.y0) / clip.height,
        )
        for m in marks
    )
    return Crop(jpeg=bytes(pix.tobytes("jpeg", jpg_quality=65)), boxes=boxes)


def render_page_jpeg(pdf_bytes: bytes, page: int, longest: int = 1600) -> bytes:
    """Render a whole page as a JPEG, e.g. for the cover.

    Its longer side is `longest` pixels: e-reader screens are 1072×1448 to
    1264×1680, so more only makes the file bigger.
    """
    with open_pdf(pdf_bytes) as doc:
        p = doc[page]
        zoom = longest / max(p.rect.width, p.rect.height)
        pix = p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        return bytes(pix.tobytes(output="jpeg", jpg_quality=85))
