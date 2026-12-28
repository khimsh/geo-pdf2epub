"""Convert every PDF in samples/ (subfolders too) and compare with the last accepted results.

    uv run python scripts/check_samples.py            # check
    uv run python scripts/check_samples.py --update   # accept the current results

For each book it records numbers (paragraphs by kind, chapters, footnotes,
bold/italic, pictures, metadata, file sizes, report notes, EPUBCheck) and the full text,
one paragraph per line. A change in either is printed, with a short text diff;
the full diff is saved next to the baseline. Exits with 1 when anything
changed, so it can run before a commit.

The baseline lives in samples/.baseline/, git-ignored like the books
themselves, so nothing copyrighted is ever committed.
"""

from __future__ import annotations

import argparse
import difflib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from geo_pdf2epub.extract import PdfError
from geo_pdf2epub.models import (
    BOLD_OFF,
    BOLD_ON,
    FOOTNOTE_REF,
    FORMULA,
    IMAGE_REF,
    ITALIC_OFF,
    ITALIC_ON,
    SPACED_OFF,
    SPACED_ON,
    ParagraphKind,
    plain,
)
from geo_pdf2epub.pipeline import Result, convert

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
BASELINE = SAMPLES / ".baseline"
DIFF_LINES = 20  # changed text lines shown per book; the rest go to the .diff file

_SHOW = str.maketrans(
    {BOLD_ON: "**", BOLD_OFF: "**", ITALIC_ON: "_", ITALIC_OFF: "_", SPACED_ON: "{", SPACED_OFF: "}"}
)


def readable(text: str) -> str:
    """Paragraph text with **bold**, _italic_, {spaced} and [^n] footnote markers."""
    text = IMAGE_REF.sub(r"[image \1] ", FOOTNOTE_REF.sub(r"[^\1]", text))
    return text.translate(_SHOW).replace("\n", " / ").replace("\t", " | ")


def text_dump(result: Result) -> list[str]:
    """The book as lines: '# chapter', '[kind] paragraph', footnotes at the end."""
    out: list[str] = []
    for chapter in result.chapters:
        out.append(f"# {chapter.title}")
        for p in chapter.paragraphs:
            kind = "" if p.kind == ParagraphKind.TEXT else f"[{p.kind.value}] "
            out.append(f"{'│ ' if p.box else ''}{kind}{readable(p.text)}")
        for fn in chapter.footnotes:
            out.append(f"[^{fn.id}] ({fn.label}) {readable(fn.text)}")
    if result.formulas:
        out = [FORMULA.sub(lambda m: f"⟦{result.formulas[ord(m[0]) - 0xF0000].reading}⟧", line) for line in out]
    return out


def stats(result: Result, epubcheck: str | None) -> dict[str, Any]:
    """Numbers that summarise a conversion; any change is worth a look."""
    paras = [p for ch in result.chapters for p in ch.paragraphs]
    kinds = Counter(p.kind.value for p in paras)
    texts = [plain(p.text) for p in paras if p.kind == ParagraphKind.TEXT]
    with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
        files = {i.filename: i.file_size for i in z.infolist() if "/chapter_" in i.filename}
        html = "".join(z.read(n).decode() for n in files)
        pictures = [i.file_size for i in z.infolist() if "/images/" in i.filename]
    notes = Counter(n.kind.value for n in result.notes)
    hyphen = [n.decision for n in result.notes if n.kind.value == "hyphen"]
    meta = result.metadata
    return {
        "chapters": len(result.chapters),
        # Deeper levels of the table of contents indented: "  სურათი I".
        "chapter titles": ["  " * (ch.level - 1) + ch.title for ch in result.chapters],
        "paragraphs": dict(sorted(kinds.items())),
        "one-word paragraphs": sum(1 for t in texts if len(t.split()) == 1),
        "footnotes": sum(len(ch.footnotes) for ch in result.chapters),
        "bold runs": html.count("<b>"),
        "italic runs": html.count("<i>"),
        "files": len(files),
        "largest file (KB)": round(max(files.values(), default=0) / 1024),
        "pictures": len(pictures),
        **({"formulas": len(result.formulas)} if result.formulas else {}),
        "pictures (KB)": round(sum(pictures) / 1024),
        "notes": dict(sorted(notes.items())),
        "hyphens kept": sum(1 for d in hyphen if d.startswith("kept")),
        "hyphens joined unseen": next(
            (int(m.group(1)) for d in hyphen if (m := re.search(r"joined (\d+) splits", d))), 0
        ),
        "metadata": {
            k: v
            for k, v in {
                "title": meta.title,
                "author": meta.author,
                "translator": meta.translator,
                "illustrator": meta.illustrator,
                "digitizer": meta.digitizer,
                "isbn": meta.isbn,
                "identifier": meta.identifier(),
            }.items()
            if v
        },
        "epubcheck": run_epubcheck(result.epub, epubcheck) if epubcheck else "not run",
    }


def run_epubcheck(book: bytes, epubcheck: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "book.epub"
        path.write_bytes(book)
        run = subprocess.run([epubcheck, str(path)], capture_output=True, text=True, timeout=300)
    m = re.search(r"Messages: (.*)", run.stdout)
    return m.group(1).strip() if m else f"exit {run.returncode}"


def check_book(
    pdf: Path, epubcheck: str | None
) -> tuple[str, dict[str, Any], list[str]] | tuple[str, str]:
    """The book's stats and text, or its name and why it can't be converted."""
    try:
        result = convert(pdf.read_bytes(), filename=pdf.stem)
    except PdfError as e:  # a scan without text, a broken file: nothing to compare
        return pdf.stem, str(e)
    return pdf.stem, stats(result, epubcheck), text_dump(result)


def compare_stats(old: dict[str, Any], new: dict[str, Any], prefix: str = "") -> list[str]:
    """'key: old -> new' for every value that differs (nested dicts by key)."""
    changes: list[str] = []
    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key), new.get(key)
        if isinstance(a, dict) and isinstance(b, dict):
            changes += compare_stats(a, b, f"{prefix}{key}.")
        elif a != b:
            changes.append(f"{prefix}{key}: {a!r} -> {b!r}")
    return changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--update", action="store_true", help="accept current results as the baseline")
    parser.add_argument("--no-epubcheck", action="store_true", help="skip EPUBCheck (faster)")
    parser.add_argument("books", nargs="*", help="only books whose file name contains this")
    args = parser.parse_args()

    pdfs = sorted(SAMPLES.rglob("*.pdf"))
    if args.books:
        pdfs = [p for p in pdfs if any(b in p.name for b in args.books)]
    if not pdfs:
        print(f"No PDFs in {SAMPLES}. Put books there to check them.")
        return 0
    epubcheck = None if args.no_epubcheck else shutil.which("epubcheck")
    if not args.no_epubcheck and not epubcheck:
        print("epubcheck not installed: skipping validation (brew install epubcheck)")

    BASELINE.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor() as pool:
        results = list(pool.map(check_book, pdfs, [epubcheck] * len(pdfs)))

    changed = 0
    for checked in results:
        if len(checked) == 2:
            print(f"\n== {checked[0]}\n   skipped: {checked[1]}")
            continue
        name, new_stats, new_text = checked
        stats_file, text_file = BASELINE / f"{name}.json", BASELINE / f"{name}.txt"
        diff_file = BASELINE / f"{name}.diff"
        print(f"\n== {name}")
        if args.update or not stats_file.exists():
            if new_stats["epubcheck"] == "not run" and stats_file.exists():
                # Updating without EPUBCheck keeps the last validation result.
                new_stats["epubcheck"] = json.loads(stats_file.read_text()).get("epubcheck")
            stats_file.write_text(json.dumps(new_stats, ensure_ascii=False, indent=1))
            text_file.write_text("\n".join(new_text) + "\n")
            diff_file.unlink(missing_ok=True)
            print("   baseline " + ("updated" if args.update else "created"))
            continue

        old_stats = json.loads(stats_file.read_text())
        if "not run" in (old_stats.get("epubcheck"), new_stats["epubcheck"]):
            new_stats["epubcheck"] = old_stats.get("epubcheck")  # skipped isn't a change
        old_text = text_file.read_text().splitlines()
        stat_changes = compare_stats(old_stats, new_stats)
        diff = list(difflib.unified_diff(old_text, new_text, "baseline", "now", n=0, lineterm=""))
        if not stat_changes and not diff:
            diff_file.unlink(missing_ok=True)
            print("   unchanged")
            continue

        changed += 1
        for change in stat_changes:
            print(f"   {change}")
        if diff:
            body = [ln for ln in diff[2:] if not ln.startswith("@@")]
            print(f"   text: {sum(ln.startswith('-') for ln in body)} lines removed, "
                  f"{sum(ln.startswith('+') for ln in body)} added")
            for ln in body[:DIFF_LINES]:
                print(f"     {ln[:160]}")
            if len(body) > DIFF_LINES:
                print(f"     … full diff: {diff_file.relative_to(ROOT)}")
            diff_file.write_text("\n".join(diff) + "\n")

    if changed:
        print(f"\n{changed} book(s) changed. If intended: uv run python scripts/check_samples.py --update")
        return 1
    print("\nAll books unchanged.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
