"""PDF -> RawLines. The only module that imports PyMuPDF."""

from __future__ import annotations

import re
import struct
import zlib
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from itertools import groupby
from typing import Any

import pymupdf

from . import formulas, legacy, loose, shapes
from .clean import LARGER_NUMBER, body_font_size
from .images import MIN_SIZE
from .models import (
    BOLD_OFF,
    BOLD_ON,
    ITALIC_OFF,
    ITALIC_ON,
    PICTURE_FONT,
    Bookmark,
    Formula,
    Box,
    Crop,
    Look,
    PageImage,
    PageShapes,
    RawLine,
    formula_char,
    plain,
)

# PyMuPDF span flag bits
_FLAG_RAISED = 1 << 0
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


# The dots between a title and its page number, in a font that doesn't say
# they are dots: a run of glyphs without Unicode, maybe after a control code.
_LEADER = re.compile("[\x00-\x08]?\ufffd{4,}")


# The room a raised sign takes, before an ending: "60° -იანი".
_AFTER_RAISED = re.compile(r"(?<=[°⁰¹²³⁴⁵⁶⁷⁸⁹]) (?=-[ა-ჿ]|[,.;])")


def normalize_text(text: str) -> str:
    return _AFTER_RAISED.sub("", _LEADER.sub(" ... ", text.translate(_NORMALIZE)))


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
    pdf_bytes: bytes,
    pages: list[int] | None = None,
    fixed: Counter[str] | None = None,
    old: legacy.OldFonts | None = None,
    found: list[Formula] | None = None,
    wide: bool = True,
    skip: Mapping[int, Sequence[Box]] | None = None,
) -> list[RawLine]:
    """Return every text line in reading order (page, then top to bottom).

    `pages` limits extraction to those 0-based page indexes. Letters read
    from a font's own table instead of the PDF's broken one (GlyphFixer)
    are counted per font in `fixed`. `old` is the result of `old_fonts`,
    worked out here if not given. With a list in `found`, formulas that don't
    fit a line of text are put there, and one character for each in the text;
    `wide` as in formulas.replace_in. Text in the boxes in `skip` (by page) is
    left out: it's part of a picture.
    """
    tables = (old or old_fonts(pdf_bytes)).tables
    lines: list[RawLine] = []
    with open_pdf(pdf_bytes) as doc:
        fixer = GlyphFixer(doc)
        pictured = actual_texts(doc)
        indexes = pages if pages is not None else range(doc.page_count)
        for index in indexes:
            page = doc[index]
            on_page = _page_lines(page, index, fixer.page(page), tables, found, wide, (skip or {}).get(index, ()))
            if index in pictured:
                on_page = merge_split_lines(
                    add_lines(on_page, picture_lines(page, index, pictured[index]))
                )
            lines.extend(on_page)
        if fixed is not None:
            fixed.update(fixer.fixed)
    return own_size(lines)


def own_size(lines: list[RawLine]) -> list[RawLine]:
    """Lines read from pictures, at a size no text in the book has.

    A picture's font size is only a guess from its height, and a guess
    that lands on a real size (an 18pt dedication) would mix the two up.
    The pictures keep one size among themselves, nudged up clear of any
    real one, so they still read as larger than the text around them.
    """
    real = {ln.font_size for ln in lines if ln.font != PICTURE_FONT}
    out: list[RawLine] = []
    for line in lines:
        if line.font == PICTURE_FONT:
            size = line.font_size
            while any(abs(size - r) < 0.5 for r in real):
                size += 0.5
            line = replace(line, font_size=size)
        out.append(line)
    return out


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
    page: pymupdf.Page,
    index: int,
    fixes: dict[Origin, str] | None = None,
    tables: Mapping[str, dict[str, str]] | None = None,
    found: list[Formula] | None = None,
    wide: bool = True,
    skip: Sequence[Box] = (),
) -> list[RawLine]:
    # "rawdict" has per-character boxes, needed to see slanted (fake italic) text.
    data: dict[str, Any] = page.get_text("rawdict")
    for span in (s for b in data["blocks"] if skip for ln in b.get("lines", []) for s in ln["spans"]):
        span["chars"] = [c for c in span["chars"] if not any(shapes.inside(tuple(c["bbox"]), b) > 0.5 for b in skip)]
    if found is not None:
        data["blocks"] = _with_formulas(page, data, fixes, tables or {}, found, wide)
    result: list[RawLine] = []
    drawn: list[int] = []  # when each line was drawn, for drop_hidden
    # As they come, blocks are in drawing order; read them top to bottom.
    # On a page of plain text, bottoms a hair apart are one row's: left to right.
    order = sorted(enumerate(data["blocks"]), key=lambda b: (b[1]["bbox"][3], b[1]["bbox"][0]))
    rows: list[list[tuple[int, Any]]] = []
    for entry in order:
        if found is not None and wide and rows and entry[1]["bbox"][3] - rows[-1][0][1]["bbox"][3] < 0.5:
            rows[-1].append(entry)
        else:
            rows.append([entry])
    order = [entry for row in rows for entry in sorted(row, key=lambda b: b[1]["bbox"][0])]
    for number, block in order:
        if block.get("type") != 0:  # 0 = text, 1 = image
            continue
        for line in block["lines"]:
            upright = tuple(line["dir"]) == (1.0, 0.0)
            spans = [
                part
                for s in line["spans"]
                for part in split_slanted(s, upright, fixes, _table(s["font"], tables or {}))
            ]
            raw = _make_line({"bbox": line["bbox"], "spans": spans}, index)
            if raw is not None:
                result.append(raw)
                drawn.append(number)
    return merge_split_lines(drop_overprints(drop_hidden(result, drawn)))


# MathType's font (also Word's equation editor's) prints signs for plain
# letters, and for digits the pieces of a brace lying over or under a row.
_MT_EXTRA = {"K": "…", "L": "⋯", "M": "⋮", "O": "⋱", "U": "∪", "I": "∩", "m": "∓", "o": "°"}
_MT_EXTRA |= dict.fromkeys("12345678", "")


def _is_mt_extra(font: str) -> bool:
    return _font_name(font).replace("-", "").startswith("MTExtra")


def _table(font: str, tables: Mapping[str, dict[str, str]]) -> Mapping[str, str] | None:
    return _MT_EXTRA if _is_mt_extra(font) else tables.get(_font_name(font))


def _glyphs(
    data: dict[str, Any], fixes: dict[Origin, str] | None, tables: Mapping[str, dict[str, str]]
) -> list[formulas.Glyph]:
    out: list[formulas.Glyph] = []
    for block in data["blocks"]:
        for line in block.get("lines", []):
            if tuple(line["dir"]) != (1.0, 0.0):
                continue
            for span in line["spans"]:
                table = _table(span["font"], tables)
                for char in span["chars"]:
                    c = table.get(char["c"], char["c"]) if table else char["c"]
                    c = (fixes or {}).get(_origin(*char["origin"]), c)
                    if _is_mt_extra(span["font"]) and not char["c"].isspace():
                        c = _MT_EXTRA.get(char["c"], formulas.UNREAD) or formulas.LYING_BRACE
                    if c:
                        text = _font_name(span["font"]) in tables or "ა" <= c <= "ჿ"
                        out.append(formulas.glyph(char, c, span["size"], text))
    return out


# The hook before a root sign's long stroke, as a share of its height.
_HOOK = 0.32


def _roots(page: pymupdf.Page) -> list[Box]:
    """Drawn root signs: a steep stroke up, and a level line from its top. The
    hook may be drawn apart, or in one go with a line of something else."""
    out: list[Box] = []
    for d in page.get_cdrawings():
        items = d.get("items", [])
        for up, over in zip(items, items[1:]):
            if up[0] != "l" or over[0] != "l":
                continue
            (ax, ay), (bx, by), (cx, cy), (dx, dy) = up[1], up[2], over[1], over[2]
            tall = ay - by
            if (
                5 < tall < 60 and 0.3 < bx - ax < 0.6 * tall
                and abs(cx - bx) < 0.5 and abs(cy - by) < 0.5 and abs(dy - cy) < 0.3 and dx - cx > 3
            ):
                out.append((ax - _HOOK * min(tall, 12), by, dx, ay))
    return out


def _with_formulas(
    page: pymupdf.Page, data: dict[str, Any], fixes: dict[Origin, str] | None,
    tables: Mapping[str, dict[str, str]], found: list[Formula], wide: bool,
) -> list[dict[str, Any]]:
    """The page's text blocks, with its formulas as single characters."""
    glyphs = _glyphs(data, fixes, tables)
    parts = formulas.find(glyphs, _drawn(page)[1], _roots(page))
    if not parts and not wide:
        return list(data["blocks"])

    def name(formula: Formula) -> str:
        found.append(formula)
        return formula_char(len(found) - 1)

    lines = [line for b in data["blocks"] if b.get("type") == 0 for line in b["lines"]]
    lines = formulas.replace_in(lines, glyphs, parts, page.number, name, wide)
    return [{"type": 0, "bbox": line["bbox"], "lines": [line]} for line in lines]


def count_formulas(pdf_bytes: bytes, old: legacy.OldFonts, pages: list[int]) -> int:
    """How many fractions, roots and tall brackets those pages have."""
    with open_pdf(pdf_bytes) as doc:
        return sum(
            part.strong
            for p in pages
            for part in formulas.find(
                _glyphs(doc[p].get_text("rawdict"), None, old.tables), _drawn(doc[p])[1], _roots(doc[p])
            )
        )


def crop_formulas(pdf_bytes: bytes, found: list[Formula]) -> list[Formula]:
    """The formulas with their pictures."""
    out: list[Formula] = []
    zoom = FORMULA_DPI / 72
    with open_pdf(pdf_bytes) as doc:
        for f in found:
            x0, y0, x1, y1 = f.box
            clip = pymupdf.Rect(x0 - 0.7, y0 - 0.3, x1 + 0.7, y1 + 0.3)
            # Moved to whole pixels, so that the same formula is the same picture.
            place = pymupdf.Matrix(zoom, 0, 0, zoom, -clip.x0 * zoom, -clip.y0 * zoom)
            pix = doc[f.page].get_displaylist().get_pixmap(
                matrix=place, clip=clip, alpha=0, colorspace=pymupdf.csGRAY
            )
            out.append(replace(f, data=_small_png(pix.samples, pix.width, pix.height, pix.stride)))
    return out


_HIGH = bytes((round(v / 17) << 4) for v in range(256))
_LOW = bytes(round(v / 17) for v in range(256))


def _small_png(gray: bytes, width: int, height: int, stride: int) -> bytes:
    """A PNG in 16 shades of gray: a book may have thousands of formulas."""
    rows: list[bytes] = []
    for y in range(height):
        row = gray[y * stride : y * stride + width]
        high, low = row[0::2].translate(_HIGH), row[1::2].translate(_LOW).ljust((width + 1) // 2, b"\0")
        packed = int.from_bytes(high, "big") | int.from_bytes(low, "big")
        rows.append(b"\0" + packed.to_bytes(len(high), "big"))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 4, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")
    )


# Small type has to stay sharp when it's enlarged.
FORMULA_DPI = 300

# Word draws a word with text effects (a chapter title in a fancy style) as
# a picture as tall as its line, about this many times the font size.
_LINE_PER_SIZE = 1.15
# Marked content in a page's own drawing: "/P <</MCID 3>> BDC ... EMC".
_MARKED = re.compile(rb"/MCID\s+(\d+)\b[^>]*>>\s*BDC(.*?)\bEMC\b", re.S)
_DRAW_IMAGE = re.compile(rb"/(\S+)\s+Do\b")
_PLACE = re.compile(rb"((?:[-\d.]+\s+){6})cm\b")


def actual_texts(doc: pymupdf.Document) -> dict[int, dict[int, str]]:
    """Words a tagged PDF stores for its pictures: page -> MCID -> text.

    Word saves a title set in WordArt-like effects as one picture per word
    (or per piece of a word) and puts the text in the structure tree as
    /ActualText, tied to the picture by its marked-content id (MCID). The
    page itself has no text for it, so without this the title is lost.
    Spaces are elements of their own, " " with no MCID: a word followed by
    one gets a trailing space, so pieces of one word join without one.
    """
    pages = {doc[i].xref: i for i in range(doc.page_count)}
    words: dict[int, tuple[int, list[int], str]] = {}  # xref -> page, MCIDs, text
    spaces: set[int] = set()
    parents: set[int] = set()
    for xref in range(1, doc.xref_length()):
        try:
            kind, text = doc.xref_get_key(xref, "ActualText")
        except Exception:  # MuPDF's errors aren't RuntimeErrors
            continue
        if kind != "string":
            continue
        kind, parent = doc.xref_get_key(xref, "P")
        if kind == "xref":
            parents.add(int(parent.split()[0]))
        if not text.strip():
            spaces.add(xref)
            continue
        page = _struct_page(doc, xref, pages)
        kind, kids = doc.xref_get_key(xref, "K")
        if page is None or kind not in ("int", "array"):
            continue
        # K: an MCID, or an array of MCIDs, MCID dicts and child elements.
        marked = re.findall(r"/MCID\s+(\d+)", kids)
        bare = re.findall(r"\d+", re.sub(r"<<.*?>>|\d+\s+\d+\s+R", " ", kids))
        ids = [int(k) for k in marked + bare]
        if ids:
            words[xref] = (page, ids, normalize_text(text))
    spaced: set[int] = set()
    for parent in parents:
        last = None
        for ref in (int(r) for r in re.findall(r"(\d+)\s+\d+\s+R", doc.xref_get_key(parent, "K")[1])):
            if ref in spaces and last is not None:
                spaced.add(last)
            last = ref if ref in words else None
    found: dict[int, dict[int, str]] = {}
    for xref, (page, ids, text) in words.items():
        for mcid in ids:
            found.setdefault(page, {})[mcid] = text
        if xref in spaced:
            found[page][ids[-1]] += " "
    return found


def _struct_page(doc: pymupdf.Document, xref: int, pages: dict[int, int]) -> int | None:
    """The page a structure element is on: its own /Pg or a parent's."""
    for _ in range(8):
        kind, ref = doc.xref_get_key(xref, "Pg")
        if kind == "xref":
            return pages.get(int(ref.split()[0]))
        kind, ref = doc.xref_get_key(xref, "P")
        if kind != "xref":
            return None
        xref = int(ref.split()[0])
    return None


def picture_lines(page: pymupdf.Page, index: int, texts: dict[int, str]) -> list[RawLine]:
    """A text line for each picture of a word that has its ActualText.

    Only marked content that draws a picture and no text counts; its place
    comes from the picture's "cm" matrix in the page's own drawing.
    """
    lines: list[RawLine] = []
    for match in _MARKED.finditer(page.read_contents()):
        text = texts.get(int(match.group(1)))
        body = match.group(2)
        if not text or b"BT" in body or not _DRAW_IMAGE.search(body):
            continue
        place = _PLACE.search(body)
        if place is None:
            continue
        a, b, c, d, e, f = (float(v) for v in place.group(1).split())
        rect = pymupdf.Rect(0, 0, 1, 1) * pymupdf.Matrix(a, b, c, d, e, f) * page.transformation_matrix
        if rect.is_empty or rect.height <= 0:
            continue
        prev = lines[-1] if lines else None
        if prev is not None and abs(prev.y0 - rect.y0) < 0.5 * rect.height:
            # The next word, or piece of a word, of the same line: its
            # text says whether a space comes between (see actual_texts).
            lines[-1] = replace(
                prev,
                text=prev.text + text,
                x0=min(prev.x0, rect.x0),
                x1=max(prev.x1, rect.x1),
                y1=max(prev.y1, rect.y1),
            )
            continue
        lines.append(
            RawLine(
                page=index,
                text=text,
                x0=rect.x0,
                y0=rect.y0,
                x1=rect.x1,
                y1=rect.y1,
                font_size=round(rect.height / _LINE_PER_SIZE, 1),
                font=PICTURE_FONT,
            )
        )
    return [replace(ln, text=ln.text.strip()) for ln in lines]


def add_lines(lines: list[RawLine], extra: list[RawLine]) -> list[RawLine]:
    """`extra` placed among `lines` by height on the page, order otherwise kept.

    A line whose spot already holds text is left out: the page has the
    words itself.
    """
    out = list(lines)
    for new in sorted(extra, key=lambda ln: (ln.y0, ln.x0)):
        if any(
            ln.text.strip()
            and ln.x0 < new.x1
            and new.x0 < ln.x1
            and ln.y0 < new.y1
            and new.y0 < ln.y1
            for ln in lines
        ):
            continue
        at = next(
            (
                i
                for i, ln in enumerate(out)
                if ln.y0 > new.y0 + 0.5 or (abs(ln.y0 - new.y0) <= 0.5 and ln.x0 > new.x0)
            ),
            len(out),
        )
        out.insert(at, new)
    return out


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


# Two lines sharing this much of the smaller one's box, and starting, ending or
# centered this close together (points), can't both be readable...
_COVERED = 0.6
_SAME_PLACE = 3.0
# ...if they're of one size, or both as large as a title. Pieces of a formula
# overlap too, but not like this.
_TITLE_SIZE = 16.0


def drop_hidden(lines: list[RawLine], drawn: list[int]) -> list[RawLine]:
    """Lines without those that another is printed over: a template's
    "1. თემის დასახელება" left under the real title. The later drawn shows."""
    hidden: set[int] = set()
    for i, a in enumerate(lines):
        for j in range(i + 1, min(i + 8, len(lines))):
            b = lines[j]
            if drawn[i] != drawn[j] and plain(a.text) != plain(b.text) and _same_place(a, b):
                hidden.add(i if drawn[i] < drawn[j] else j)
    return [ln for i, ln in enumerate(lines) if i not in hidden]


def _same_place(a: RawLine, b: RawLine) -> bool:
    if _shared(a, b) < _COVERED:
        return False
    if min(a.font_size, b.font_size) >= _TITLE_SIZE:
        return True
    ends = (a.x0 - b.x0, a.x1 - b.x1, (a.x0 + a.x1 - b.x0 - b.x1) / 2)
    return (
        abs(a.font_size - b.font_size) < 0.5
        and abs(a.y0 - b.y0) < _SAME_PLACE
        and min(map(abs, ends)) < _SAME_PLACE
        and min(len(plain(a.text).strip()), len(plain(b.text).strip())) >= 3
    )


def _shared(a: RawLine, b: RawLine) -> float:
    """The overlap of two lines, as a share of the smaller."""
    width = min(a.x1, b.x1) - max(a.x0, b.x0)
    height = min(a.y1, b.y1) - max(a.y0, b.y0)
    smaller = min(a.width * a.height, b.width * b.height)
    return width * height / smaller if width > 0 and height > 0 and smaller > 0 else 0.0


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
        raised=a.raised + b.raised,
    )


def raised_numbers(spans: list[dict[str, Any]]) -> tuple[str, ...]:
    """Whole numbers printed raised: "³" set as a small, lifted 3."""
    runs = groupby(
        (s for s in spans if s["text"].strip()), lambda s: bool(s["flags"] & _FLAG_RAISED)
    )
    texts = ("".join(s["text"] for s in run).strip() for up, run in runs if up)
    return tuple(t for t in texts if re.fullmatch(r"[0-9]{1,3}", t))


def char_slant(char: dict[str, Any], span: dict[str, Any]) -> float:
    """How far a glyph leans: 0 for upright text, ~0.33 for Word's fake italic."""
    depth = -span["descender"] * span["size"]
    if depth <= 0:
        return 0.0
    return float((char["origin"][0] - char["bbox"][0]) / depth)


def _covered(space: dict[str, Any], after: dict[str, Any]) -> bool:
    """A space the next letter is printed on: a left-over break point inside
    a word ("კილო მეტრებამდე"), not a space anyone sees."""
    x0, _, x1, _ = space["bbox"]
    return not after["c"].isspace() and bool(x1 - x0 > 0.5) and bool(after["bbox"][0] <= x0 + 0.2 * (x1 - x0))


def split_slanted(
    span: dict[str, Any],
    upright: bool = True,
    fixes: dict[Origin, str] | None = None,
    table: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Turn a rawdict span into "dict"-style spans, split where slant changes.

    Each part gets "text" and a "slanted" flag; spaces join the run they're in.
    `fixes` are letters by position from GlyphFixer; `table` translates a
    pre-Unicode Georgian font (legacy.py).
    """
    parts: list[dict[str, Any]] = []
    chars = span["chars"]
    for char, after in zip(chars, [*chars[1:], None]):
        if after is not None and upright and char["c"] == " " and _covered(char, after):
            continue
        c: str = table.get(char["c"], char["c"]) if table else char["c"]
        if fixes:
            c = fixes.get(_origin(*char["origin"]), c)
        if not c:
            continue  # an old font's character that prints as nothing
        slanted = upright and not c.isspace() and char_slant(char, span) >= _MIN_SLANT
        if parts and (c.isspace() or parts[-1]["slanted"] == slanted):
            parts[-1]["text"] += c
        else:
            parts.append({**span, "text": c, "slanted": slanted, "chars": None})
    return parts


# The capitals of the old Georgian fonts (AcadMtavr beside AcadNusx) have no
# bold flag, but are what bold is for: headings, and a dictionary's words.
_OLD_CAPITALS = re.compile(r"(acad|lit|dumba)mtavr", re.IGNORECASE)


def span_style(span: dict[str, Any]) -> tuple[bool, bool]:
    """(bold, italic) of a span, from its flags, its font name or its slant."""
    name = span["font"].lower()
    bold = bool(span["flags"] & _FLAG_BOLD) or any(n in name for n in _BOLD_NAMES)
    bold = bold or _OLD_CAPITALS.search(name) is not None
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
        raised=raised_numbers(spans),
    )


def page_shapes(
    pdf_bytes: bytes, lines: list[RawLine], pages: Collection[int] | None = None,
    old: legacy.OldFonts | None = None,
) -> dict[int, PageShapes]:
    """What each page draws besides its text (shapes.py), for all pages or some."""
    tables = (old or old_fonts(pdf_bytes)).tables
    by_page: dict[int, list[RawLine]] = defaultdict(list)
    for line in lines:
        by_page[line.page].append(line)
    title = body_font_size(lines) + LARGER_NUMBER if lines else 0.0
    out: dict[int, PageShapes] = {}
    with open_pdf(pdf_bytes) as doc:
        for index in pages if pages is not None else range(doc.page_count):
            out[index] = _shapes(doc[index], by_page[index], title, tables)
    if pages is not None:
        return out
    small = {p: [ln for ln in found if ln.font_size < title] for p, found in by_page.items()}
    return {
        p: replace(s, pictures=tuple(shapes.with_labels(b, small.get(p, [])) for b in s.pictures))
        for p, s in shapes.without_decoration(out).items()
    }


def _shapes(
    page: pymupdf.Page, lines: list[RawLine], title: float, tables: Mapping[str, dict[str, str]]
) -> PageShapes:
    whole = tuple(page.rect)
    drawn, rules = _drawn(page)
    raw: dict[str, Any] = {}  # the page's characters, read when a table needs them

    def text_in(cell: Box) -> str | None:
        if not raw:
            raw.update(page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES))
        return _cell_text(raw, cell, tables)

    grids = shapes.grids(rules, text_in, whole)
    placed = [
        box for i in page.get_image_info()
        if shapes.area(box := shapes.overlap(tuple(i["bbox"]), whole)) > 0
    ]
    frames = [f for f in shapes.frames(drawn, lines, whole, title) if not any(shapes.inside(f, g.box) > 0.8 for g in grids)]
    pictures = shapes.pictures(placed, drawn, lines, whole, [g.box for g in grids], frames, title)
    pictures = [p for p in pictures if not any(shapes.inside(p, g.box) > 0.8 for g in grids)]
    grids = [g for g in grids if not any(shapes.inside(g.box, p) > 0.8 for p in pictures)]
    return PageShapes(page.rect.width, page.rect.height, tuple(pictures), tuple(frames), tuple(grids))


def _drawn(page: pymupdf.Page) -> tuple[list[Box], list[Box]]:
    """The page's drawings as boxes, cut to what their clipping lets show; and
    the lines and rectangles they're made of."""
    whole: Box = tuple(page.rect)
    clips: list[tuple[int, Box]] = []  # the open clips, by level
    drawn: list[Box] = []
    rules: list[Box] = []
    for d in page.get_cdrawings(extended=True):
        level = d.get("level", 0)
        while clips and clips[-1][0] >= level:
            clips.pop()
        view = clips[-1][1] if clips else whole
        if d["type"] == "clip":
            clips.append((level, shapes.overlap(tuple(d["scissor"]), view)))
            continue
        if d["type"] == "group":
            continue
        box = shapes.overlap(tuple(d["rect"]), view)
        if box[2] < box[0] or box[3] < box[1]:
            continue
        drawn.append(box)
        for item in d["items"]:
            if item[0] == "l":
                (ax, ay), (bx, by) = item[1], item[2]
                if min(abs(ax - bx), abs(ay - by)) > 0.5:
                    continue  # slanted: part of a picture
                piece: Box = (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
            elif item[0] == "re":
                piece = tuple(item[1])
            else:
                continue
            piece = shapes.overlap(piece, view)
            if piece[2] >= piece[0] and piece[3] >= piece[1]:
                rules.append(piece)
    return drawn, rules


def _cell_text(raw: dict[str, Any], cell: Box, tables: Mapping[str, dict[str, str]]) -> str:
    """The text whose characters lie in a table's cell, its lines joined."""
    parts: list[str] = []
    for block in raw["blocks"]:
        if block.get("type") != 0 or shapes.inside(cell, tuple(block["bbox"])) == 0:
            continue
        for line in block["lines"]:
            spans = []
            for span in line["spans"]:
                chars = [
                    c for c in span["chars"]
                    if cell[0] <= (c["bbox"][0] + c["bbox"][2]) / 2 <= cell[2]
                    and cell[1] <= (c["bbox"][1] + c["bbox"][3]) / 2 <= cell[3]
                ]
                if chars:
                    table = _table(span["font"], tables)
                    spans += split_slanted({**span, "chars": chars}, False, None, table)
            made = _make_line({"bbox": line["bbox"], "spans": spans}, 0) if spans else None
            if made is not None:
                parts.append(made.text.strip())
    return " ".join(parts)


def crop_picture(page: pymupdf.Page, box: Box, key: int) -> PageImage:
    """Part of a page as a picture, as printed: with its labels and lines."""
    edge = 1.5
    clip = pymupdf.Rect(box[0] - edge, box[1] - edge, box[2] + edge, box[3] + edge) & page.rect
    zoom = PICTURE_DPI / 72
    pix = page.get_displaylist().get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=0)
    if pix.is_unicolor:
        return PageImage(page.number, *box, key=key, data=b"")  # hidden, or nothing
    # A photograph is much smaller as JPEG; line art is, and looks better, as PNG.
    png, jpeg = pix.tobytes("png"), pix.tobytes("jpeg", jpg_quality=85)
    data, ext = (png, "png") if len(png) <= 1.5 * len(jpeg) else (jpeg, "jpg")
    return PageImage(page.number, *box, key=key, data=data, ext=ext)


def loose_spots(
    pdf_bytes: bytes, lines: list[RawLine], taken: Mapping[int, Sequence[Box]],
    found_formulas: Sequence[Formula] = (),
) -> dict[int, list[Box]]:
    """Spots to keep as printed (loose.py), by page; `lines` without page
    numbers and the like, `taken` the pictures and tables known already."""
    by_page: defaultdict[int, list[RawLine]] = defaultdict(list)
    for line in lines:
        by_page[line.page].append(line)
    own: defaultdict[int, list[Box]] = defaultdict(list)
    for f in found_formulas:
        own[f.page].append(f.box)
    title = body_font_size(lines) + LARGER_NUMBER if lines else 0.0
    with open_pdf(pdf_bytes) as doc:
        return {
            p: found for p, on in by_page.items()
            if (found := loose.spots(on, _drawn(doc[p])[0], taken.get(p, ()), tuple(doc[p].rect), title, own[p]))
        }


def small_figures(
    pdf_bytes: bytes, lines: list[RawLine], taken: Mapping[int, Sequence[Box]]
) -> dict[int, list[Box]]:
    """Diagrams drawn as one shape, with their labels (loose.figures), by page."""
    by_page: defaultdict[int, list[RawLine]] = defaultdict(list)
    for line in lines:
        by_page[line.page].append(line)
    out: dict[int, list[Box]] = {}
    with open_pdf(pdf_bytes) as doc:
        for p, on in by_page.items():
            curved = [
                (tuple(d["rect"]), len(d["items"])) for d in doc[p].get_cdrawings()
                if any(i[0] == "c" for i in d["items"])
                and shapes.area(tuple(d["rect"])) < loose.BACKDROP * shapes.area(tuple(doc[p].rect))
            ]
            if curved and (found := loose.figures(on, curved, _drawn(doc[p])[0], taken.get(p, ()))):
                out[p] = found
    return out


def crop_pictures(pdf_bytes: bytes, boxes: list[tuple[int, Box]]) -> list[PageImage]:
    """Parts of pages (page, box) as pictures; keys follow the order given."""
    with open_pdf(pdf_bytes) as doc:
        return [crop_picture(doc[p], box, _INLINE_KEY + n) for n, (p, box) in enumerate(boxes)]


# Sharp on an e-reader at the size it has on paper, and somewhat larger.
PICTURE_DPI = 200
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
            drawn = None  # the page, read once for all its inline pictures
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
                    key = _INLINE_KEY + len(found)
                    if min(box.width, box.height) < MIN_SIZE:
                        encoded = b"", "png"  # too small to be used (images.py)
                    else:
                        drawn = drawn or page.get_displaylist()
                        zoom = pymupdf.Matrix(150 / 72, 150 / 72)
                        encoded = drawn.get_pixmap(matrix=zoom, clip=box, alpha=0).tobytes("png"), "png"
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


# This much of a font's text is enough to recognise it by.
_FONT_SAMPLE = 20_000


def _font_name(name: str) -> str:
    """A font's name without the subset prefix ("ABCDEF+")."""
    return name.split("+", 1)[-1]


def old_fonts(pdf_bytes: bytes) -> legacy.OldFonts:
    """The PDF's pre-Unicode Georgian fonts, recognised by their text."""
    texts: defaultdict[str, list[str]] = defaultdict(list)
    sizes: Counter[str] = Counter()
    with open_pdf(pdf_bytes) as doc:
        for page in doc:
            fonts = {_font_key(font[3]) for font in page.get_fonts()}
            if fonts and all(sizes[f] >= _FONT_SAMPLE for f in fonts):
                continue  # nothing new to learn here
            data: dict[str, Any] = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
            for block in data["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        texts[_font_name(span["font"])].append(span["text"])
                        sizes[_font_key(span["font"])] += len(span["text"])
    return legacy.recognise({font: "\n".join(parts) for font, parts in texts.items()})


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
