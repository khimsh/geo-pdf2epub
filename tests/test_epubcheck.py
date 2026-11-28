"""Validate generated EPUBs with EPUBCheck (skipped if it isn't installed)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from geo_pdf2epub.pipeline import convert

EPUBCHECK = shutil.which("epubcheck")


@pytest.mark.skipif(EPUBCHECK is None, reason="epubcheck not installed")
def test_sample_passes_epubcheck(sample_pdf: bytes, tmp_path: Path) -> None:
    assert EPUBCHECK is not None
    book = tmp_path / "sample.epub"
    book.write_bytes(convert(sample_pdf, title="ზღვის ხმა", author="ავტორი").epub)
    run = subprocess.run(
        [EPUBCHECK, str(book)], capture_output=True, text=True, timeout=120
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "No errors or warnings detected." in run.stdout
