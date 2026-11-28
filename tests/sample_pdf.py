"""Builds a small Georgian test PDF, so no real (copyrighted) book is needed.

Run directly to write samples/sample.pdf:  uv run python tests/sample_pdf.py
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

FONT_CANDIDATES = [
    Path("/System/Library/Fonts/SFGeorgian.ttf"),  # macOS
    Path("/usr/share/fonts/truetype/noto/NotoSansGeorgian-Regular.ttf"),  # Debian/Ubuntu
    Path("/usr/share/fonts/noto/NotoSansGeorgian-Regular.ttf"),  # Arch/Fedora
]
# For punctuation and digits ("—" is not in the built-in Latin-1 fonts)
LATIN_FONT_CANDIDATES = [
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),  # macOS
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),  # Debian/Ubuntu
    Path("/usr/share/fonts/TTF/DejaVuSans.ttf"),  # Arch
]

# Line breaks are fixed on purpose, to cover the cases the pipeline must handle:
# a hyphen that splits a word (ფანჯ-რასთან) and one that belongs to the word
# (ნელ-ნელა, also seen mid-line), dialogue lines, a header and a page number.
BODY = [
    "ღამე იყო. ქალაქი ნელ-ნელა იძინებდა, ქუჩებში კი",
    "მხოლოდ ქარი დადიოდა. ბებერი მეზღვაური ფანჯ-",
    "რასთან იჯდა და ზღვას უყურებდა.",
    "— რას ფიქრობ? — ჰკითხა ქალიშვილმა.",
    "— არაფერს, — უპასუხა მან და ნელ-",
    "ნელა წამოდგა.",
]


def find_font() -> Path | None:
    return next((p for p in FONT_CANDIDATES if p.exists()), None)


def make_sample_pdf(font: Path) -> bytes:
    doc = pymupdf.open()
    w, h = 420, 595  # A5

    geo_font = pymupdf.Font(fontfile=str(font))
    latin_path = next((p for p in LATIN_FONT_CANDIDATES if p.exists()), None)
    if latin_path is None:
        raise RuntimeError("No Latin font found; add one to LATIN_FONT_CANDIDATES.")
    latin_font = pymupdf.Font(fontfile=str(latin_path))

    def text(page: pymupdf.Page, x: float, y: float, s: str, size: float) -> None:
        # Georgian fonts often lack punctuation and digits, so draw each run
        # of Georgian letters in the Georgian font and everything else
        # (spaces, "-", "—", ",", digits) in Helvetica, like real books do.
        for run in re.findall(r"[ა-ჿ]+|[^ა-ჿ]+", s):
            if "ა" <= run[0] <= "ჿ":
                page.insert_text(
                    (x, y), run, fontsize=size, fontname="geo", fontfile=str(font)
                )
                x += geo_font.text_length(run, fontsize=size)
            else:
                page.insert_text(
                    (x, y), run, fontsize=size, fontname="lat", fontfile=str(latin_path)
                )
                x += latin_font.text_length(run, fontsize=size)

    cover = doc.new_page(width=w, height=h)
    text(cover, 120, 250, "ზღვის ხმა", 32)
    text(cover, 150, 300, "მოთხრობა", 16)

    page = doc.new_page(width=w, height=h)
    text(page, 160, 40, "ზღვის ხმა", 9)  # running header
    text(page, 140, 110, "თავი პირველი", 18)  # chapter heading
    y = 160.0
    for i, line in enumerate(BODY):
        indent = 15 if i in (0, 3, 4) else 0  # paragraph starts
        text(page, 50 + indent, y, line, 11)
        y += 16
    text(page, 205, 560, "1", 9)  # page number

    data = doc.tobytes()
    doc.close()
    return bytes(data)


if __name__ == "__main__":
    font = find_font()
    if font is None:
        raise SystemExit("No Georgian font found; add one to FONT_CANDIDATES.")
    out = Path("samples/sample.pdf")
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(make_sample_pdf(font))
    print(f"Wrote {out}")
