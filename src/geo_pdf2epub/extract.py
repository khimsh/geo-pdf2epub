"""PDF -> RawLines. The only module that imports PyMuPDF."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pymupdf

from .models import RawLine

# PyMuPDF span flag bits
_FLAG_ITALIC = 1 << 1
_FLAG_BOLD = 1 << 4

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


def open_pdf(pdf_bytes: bytes) -> pymupdf.Document:
    return pymupdf.open(stream=pdf_bytes, filetype="pdf")


def extract_lines(pdf_bytes: bytes, pages: list[int] | None = None) -> list[RawLine]:
    """Return every text line in reading order (page, then top to bottom).

    `pages` limits extraction to those 0-based page indexes.
    """
    lines: list[RawLine] = []
    with open_pdf(pdf_bytes) as doc:
        indexes = pages if pages is not None else range(doc.page_count)
        for index in indexes:
            lines.extend(_page_lines(doc[index], index))
    return lines


def _page_lines(page: pymupdf.Page, index: int) -> list[RawLine]:
    data: dict[str, Any] = page.get_text("dict", sort=True)
    result: list[RawLine] = []
    for block in data["blocks"]:
        if block.get("type") != 0:  # 0 = text, 1 = image
            continue
        for line in block["lines"]:
            raw = _make_line(line, index)
            if raw is not None:
                result.append(raw)
    return result


def _make_line(line: dict[str, Any], page: int) -> RawLine | None:
    spans = [s for s in line["spans"] if s["text"]]
    # "�" in the text means a glyph had no Unicode mapping in the PDF;
    # it's kept so it's visible (a later stage could report it as a Note).
    text = normalize_text("".join(s["text"] for s in spans))
    if not text.strip():
        return None

    # The "main" span is the one with the most characters; a line with a
    # single italic word should still count as a regular line.
    main = max(spans, key=lambda s: len(s["text"].strip()))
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
        bold=bool(main["flags"] & _FLAG_BOLD),
        italic=bool(main["flags"] & _FLAG_ITALIC),
    )


def render_page_jpeg(pdf_bytes: bytes, page: int, width: int = 1600) -> bytes:
    """Render a whole page as a JPEG, e.g. for the cover."""
    with open_pdf(pdf_bytes) as doc:
        p = doc[page]
        zoom = width / p.rect.width
        pix = p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        return bytes(pix.tobytes(output="jpeg", jpg_quality=85))
