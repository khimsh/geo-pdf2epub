"""Rebuild src/geo_pdf2epub/letter_pairs.txt from the books in samples/.

    uv run python scripts/make_letter_pairs.py

Counts which letter follows which in the Unicode Georgian text of every
sample. Only the statistics are stored, one digit per pair.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pymupdf

from geo_pdf2epub.legacy import ALPHABET

ROOT = Path(__file__).resolve().parent.parent


def pairs(path: Path) -> Counter[tuple[str, str]]:
    found: Counter[tuple[str, str]] = Counter()
    with pymupdf.open(path) as doc:
        for page in doc:
            for word in re.findall("[ა-ჰ]+", page.get_text()):
                found.update(zip(word, word[1:]))
    return found


def main() -> None:
    total: Counter[tuple[str, str]] = Counter()
    with ProcessPoolExecutor(6) as pool:
        for found in pool.map(pairs, sorted((ROOT / "samples").rglob("*.pdf"))):
            total += found
    n = sum(total.values())
    even = math.log(1 / len(ALPHABET) ** 2)
    rows = []
    for a in ALPHABET:
        # 0-9 for a log-likelihood ratio of -6 to 3, against letters at random.
        scores = (math.log((total[a, b] + 0.5) / n) - even for b in ALPHABET)
        rows.append("".join(str(min(9, max(0, round(s + 6)))) for s in scores))
    out = ROOT / "src" / "geo_pdf2epub" / "letter_pairs.txt"
    out.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"{n} pairs -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
