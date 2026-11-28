from __future__ import annotations

import io
import zipfile
from pathlib import Path

from typer.testing import CliRunner

from geo_pdf2epub.cli import app
from geo_pdf2epub.models import Note, NoteKind
from geo_pdf2epub.pipeline import convert
from geo_pdf2epub.report import format_report


def all_chapters(z: zipfile.ZipFile) -> str:
    return "".join(
        z.read(n).decode() for n in sorted(z.namelist()) if "/chapter_" in n
    )


def test_convert_makes_epub_with_cover(sample_pdf: bytes) -> None:
    result = convert(sample_pdf, title="ზღვის ხმა", author="ავტორი")
    with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
        names = z.namelist()
        assert names[0] == "mimetype"  # EPUB spec: must be the first entry
        assert "EPUB/cover.jpg" in names
        text = all_chapters(z)
    assert "ნელა წამოდგა." in text
    assert "მოთხრობა" not in text  # cover page text is not in the body
    assert "<h1>თავი პირველი</h1>" in text


def test_convert_without_cover(sample_pdf: bytes) -> None:
    result = convert(sample_pdf, title="t", cover_page=None)
    with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
        assert "EPUB/cover.jpg" not in z.namelist()
        assert "მოთხრობა" in all_chapters(z)


def test_title_and_author_are_stripped(sample_pdf: bytes) -> None:
    result = convert(sample_pdf, title="ზღვის ხმა ", author=" ავტორი ")
    with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
        opf = z.read("EPUB/content.opf").decode()
    assert "<dc:title>ზღვის ხმა</dc:title>" in opf
    assert ">ავტორი</dc:creator>" in opf


def test_report_format() -> None:
    notes = [
        Note(page=4, kind=NoteKind.HYPHEN, context="ნელ-|ნელა", decision="kept"),
        Note(page=0, kind=NoteKind.HEADING, context="თავი I", decision="heading"),
    ]
    assert format_report(notes).splitlines() == [
        "p.1    heading  'თავი I' -> heading",
        "p.5    hyphen   'ნელ-|ნელა' -> kept",
    ]
    assert format_report([]) == "No uncertain decisions.\n"


def test_cli_convert(sample_pdf: bytes, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(sample_pdf)
    result = CliRunner().invoke(app, ["convert", str(pdf)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "book.epub").exists()
    assert (tmp_path / "book.report.txt").exists()


def test_cli_lines_json(sample_pdf: bytes, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(sample_pdf)
    out = tmp_path / "lines.json"
    result = CliRunner().invoke(app, ["lines", str(pdf), "-p", "2", "--json", str(out)])
    assert result.exit_code == 0, result.output
    assert "თავი პირველი" in result.output
    # and the JSON can be converted without the PDF
    result = CliRunner().invoke(app, ["convert", str(out)])
    assert result.exit_code == 0, result.output
