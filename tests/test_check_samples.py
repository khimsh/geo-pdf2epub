"""The helpers of scripts/check_samples.py (the script itself needs real books)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from geo_pdf2epub.models import BOLD_OFF, BOLD_ON, ITALIC_OFF, ITALIC_ON, footnote_ref
from geo_pdf2epub.pipeline import convert


def load_script() -> ModuleType:
    path = Path(__file__).parent.parent / "scripts" / "check_samples.py"
    spec = importlib.util.spec_from_file_location("check_samples", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = load_script()


def test_readable_shows_styles_footnotes_and_verse_lines() -> None:
    text = f"{BOLD_ON}ერთი{BOLD_OFF} {ITALIC_ON}ორი{ITALIC_OFF}{footnote_ref(3)}\nსამი"
    assert check.readable(text) == "**ერთი** _ორი_[^3] / სამი"


def test_compare_stats_reports_nested_changes() -> None:
    old = {"footnotes": 32, "paragraphs": {"text": 10, "verse": 1}, "same": "x"}
    new = {"footnotes": 31, "paragraphs": {"text": 11}, "same": "x"}
    assert check.compare_stats(old, new) == [
        "footnotes: 32 -> 31",
        "paragraphs.text: 10 -> 11",
        "paragraphs.verse: 1 -> None",
    ]


def test_stats_and_text_dump_of_sample(sample_pdf: bytes) -> None:
    result = convert(sample_pdf, filename="ავტორი - ზღვის ხმა")
    stats = check.stats(result, epubcheck=None)
    assert stats["chapters"] == len(result.chapters)
    assert stats["metadata"]["author"] == "ავტორი"
    assert stats["epubcheck"] == "not run"
    dump = check.text_dump(result)
    assert any(line.startswith("# ") for line in dump)
    assert any("ნელა წამოდგა." in line for line in dump)
