from __future__ import annotations

import pytest

from sample_pdf import find_font, make_sample_pdf


@pytest.fixture(scope="session")
def sample_pdf() -> bytes:
    font = find_font()
    if font is None:
        pytest.skip("no Georgian font installed to build the sample PDF")
    return make_sample_pdf(font)
