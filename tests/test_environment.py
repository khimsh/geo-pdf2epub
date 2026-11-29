"""On CI, the tools that other tests skip without must be installed."""

from __future__ import annotations

import os
import shutil

import pytest

from sample_pdf import find_font


@pytest.mark.skipif(not os.environ.get("CI"), reason="only checked on CI")
def test_ci_has_georgian_font_and_epubcheck() -> None:
    assert find_font() is not None, "no Georgian font: sample PDF tests would be skipped"
    assert shutil.which("epubcheck"), "no epubcheck: validation tests would be skipped"
