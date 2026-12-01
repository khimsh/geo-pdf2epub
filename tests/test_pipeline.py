from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from geo_pdf2epub.cli import app
from geo_pdf2epub.extract import PdfError
from geo_pdf2epub.models import Note, NoteKind
from geo_pdf2epub.pipeline import convert
from geo_pdf2epub.report import format_report


def plain_output(output: str) -> str:
    """CLI output without colours and error-box borders, words single-spaced.

    Rich colours and boxes errors on CI (it detects GitHub Actions), and may
    wrap a message inside the box.
    """
    text = re.sub(r"\x1b\[[0-9;]*m", "", output)
    return " ".join(re.sub(r"[│╭╮╰╯─]", " ", text).split())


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
    assert format_report(notes, "en").splitlines() == [
        "p.1    heading  'თავი I' -> heading",
        "p.5    hyphen   'ნელ-|ნელა' -> kept",
    ]
    assert format_report([], "en") == "No uncertain decisions.\n"


def test_report_in_georgian() -> None:
    from geo_pdf2epub.messages import MESSAGES, note

    notes = [
        note(24, NoteKind.HYPHEN, "hyphen.kept_counts", "ერთ-|ერთი",
             hyphenated="ერთ-ერთი", n_hyphenated=14, joined="ერთერთი", n_joined=0),
        note(1, NoteKind.METADATA, "metadata", "გიორგი ხარაიშვილი", field="translator",
             source="line", at=2, line="თარგმნა გიორგი ხარაიშვილმა"),
        note(1, NoteKind.IMAGE, "image.small", count=13, size="40"),
    ]
    assert format_report(notes).splitlines() == [
        "გვ. 2    სურათი      '13 სურათი' → 40pt-ზე პატარაა: მორთულობა ან ასოები, გამოტოვებულია",
        "გვ. 2    მონაცემები  'გიორგი ხარაიშვილი' → მთარგმნელი აღებულია: გვ. 2 („თარგმნა გიორგი ხარაიშვილმა“)",
        "გვ. 25   გადატანა    'ერთ-|ერთი' → დეფისი დარჩა: 'ერთ-ერთი' ×14, 'ერთერთი' ×0",
    ]
    # The English text is kept on the note, for tests and the sample check.
    assert notes[0].decision == "kept: 'ერთ-ერთი' ×14 vs 'ერთერთი' ×0"
    assert notes[2].context == "13 picture(s)"
    assert format_report([]) == "გადასამოწმებელი გადაწყვეტილებები არ არის.\n"
    # Every message has both languages.
    assert all(set(langs) == {"en", "ka"} for langs in MESSAGES.values())


def test_cli_report_language(sample_pdf: bytes, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(sample_pdf)
    CliRunner().invoke(app, ["convert", str(pdf), "--report"])
    assert (tmp_path / "book.report.txt").read_text().startswith("გვ. ")
    result = CliRunner().invoke(app, ["convert", str(pdf), "--report", "--report-lang", "en"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "book.report.txt").read_text().startswith("p.")


def test_cli_convert(sample_pdf: bytes, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(sample_pdf)
    result = CliRunner().invoke(app, ["convert", str(pdf)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "book.epub").exists()
    assert not (tmp_path / "book.report.txt").exists()  # only with --report

    result = CliRunner().invoke(app, ["convert", str(pdf), "--report"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "book.report.txt").exists()


def test_cli_converts_a_folder_into_another(sample_pdf: bytes, tmp_path: Path) -> None:
    books = tmp_path / "books"
    books.mkdir()
    for name in ("ერთი.pdf", "ორი.pdf"):
        (books / name).write_bytes(sample_pdf)
    (books / "notes.txt").write_text("not a book")
    out = tmp_path / "out"
    result = CliRunner().invoke(app, ["convert", str(books), "-o", str(out), "-j", "2"])
    assert result.exit_code == 0, result.output
    assert sorted(p.name for p in out.iterdir()) == ["ერთი.epub", "ორი.epub"]
    assert "Converted 2 of 2 books." in result.output


def test_cli_batch_goes_on_after_a_broken_pdf(sample_pdf: bytes, tmp_path: Path) -> None:
    good, bad = tmp_path / "good.pdf", tmp_path / "bad.pdf"
    good.write_bytes(sample_pdf)
    bad.write_bytes(b"not a pdf")
    result = CliRunner().invoke(app, ["convert", str(bad), str(good)])
    assert result.exit_code == 1
    assert (tmp_path / "good.epub").exists()
    assert "Converted 1 of 2 books." in result.output


def test_cli_refuses_one_book_options_for_many(sample_pdf: bytes, tmp_path: Path) -> None:
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    a.write_bytes(sample_pdf)
    b.write_bytes(sample_pdf)
    result = CliRunner().invoke(app, ["convert", str(a), str(b), "--title", "x"])
    assert result.exit_code != 0
    assert "--title is for one book" in plain_output(result.output)
    result = CliRunner().invoke(app, ["convert", str(a), str(b), "-o", str(tmp_path / "x.epub")])
    assert result.exit_code != 0
    assert not (tmp_path / "a.epub").exists()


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


def test_first_page_with_story_text_is_not_dropped_as_a_cover() -> None:
    from geo_pdf2epub.models import RawLine
    from geo_pdf2epub.pipeline import _is_cover

    def row(page: int, text: str) -> RawLine:
        return RawLine(page=page, text=text, x0=0, y0=0, x1=1, y1=1, font_size=11, font="f")

    cover = [row(0, "ხულიო კორტასარი"), row(0, "კატების ორიენტაცია")]
    story = [*cover, *(row(0, "როცა ალანა და ოსირისი მიმზერენ, მათ თვალებში") for _ in range(12))]
    assert _is_cover(cover, 0)
    assert not _is_cover(story, 0)


def _pdf(*texts: str, password: str | None = None) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    for text in texts:
        doc.new_page().insert_text((72, 72), text)
    if password:
        return bytes(doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password))
    return bytes(doc.tobytes())


def test_scanned_pdf_is_refused() -> None:
    with pytest.raises(PdfError, match="no text"):
        convert(_pdf("", "", ""))


def test_password_protected_pdf_is_refused() -> None:
    with pytest.raises(PdfError, match="password"):
        convert(_pdf("hello world " * 5, password="x"))


def test_damaged_pdf_is_refused() -> None:
    with pytest.raises(PdfError, match="not a PDF"):
        convert(b"nope")


def test_cover_page_past_the_end_is_refused(sample_pdf: bytes) -> None:
    with pytest.raises(PdfError, match="past the end"):
        convert(sample_pdf, cover_page=999)


def test_cli_rejects_cover_page_zero_and_negative_jobs(tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(_pdf("ტექსტი " * 20))
    runner = CliRunner()
    assert runner.invoke(app, ["convert", str(pdf), "--cover-page", "0"]).exit_code == 2
    assert runner.invoke(app, ["convert", str(pdf), str(pdf), "-j", "-1"]).exit_code == 2


def test_cli_explains_a_bad_pdf_without_a_traceback(tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"nope")
    result = CliRunner().invoke(app, ["convert", str(pdf)])
    assert result.exit_code == 1
    assert "not a PDF, or the file is damaged" in plain_output(result.output)
    assert "FileDataError" not in result.output


def test_unmapped_glyphs_are_reported() -> None:
    from geo_pdf2epub.models import RawLine
    from geo_pdf2epub.pipeline import convert_lines

    def line(page: int, y: float, text: str) -> RawLine:
        return RawLine(page=page, text=text, x0=72, y0=y, x1=500, y1=y + 12, font_size=11, font="F")

    lines = [line(p, 72 + 14 * i, f"ტექსტი სტრიქონი {p} {i}") for p in range(3) for i in range(5)]
    lines[7] = line(1, 100, "გა��ფუჭებული �ექსტი")
    result = convert_lines(lines, title="t")
    found = [n for n in result.notes if n.key == "text.unmapped"]
    assert len(found) == 1
    assert found[0].page == 1
    assert found[0].decision.startswith("3 characters on 1 page(s)")
    assert "(pages 2)" in found[0].decision


def test_cli_rejects_a_bad_isbn_or_date(tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(_pdf("ტექსტი " * 20))
    runner = CliRunner()
    bad_isbn = runner.invoke(app, ["convert", str(pdf), "--isbn", "978-9941-0-1234-0"])
    assert bad_isbn.exit_code == 2 and "not a valid ISBN" in plain_output(bad_isbn.output)
    bad_date = runner.invoke(app, ["convert", str(pdf), "--date", "30.03.2024"])
    assert bad_date.exit_code == 2 and "2024-03-30" in plain_output(bad_date.output)
    ok = runner.invoke(app, ["convert", str(pdf), "--isbn", "978-0-306-40615-7", "--date", "2024-03"])
    assert ok.exit_code == 0, ok.output


def test_epub_is_compressed_with_mimetype_first_and_stored(sample_pdf: bytes) -> None:
    result = convert(sample_pdf, title="t")
    with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
        infos = z.infolist()
    assert infos[0].filename == "mimetype"
    assert infos[0].compress_type == zipfile.ZIP_STORED
    chapters = [i for i in infos if i.filename.endswith(".xhtml")]
    assert chapters and all(i.compress_type == zipfile.ZIP_DEFLATED for i in chapters)


def test_convert_leaves_the_callers_metadata_alone(sample_pdf: bytes) -> None:
    from geo_pdf2epub.metadata import Metadata

    meta = Metadata(title=" ზღვის ხმა ")
    convert(sample_pdf, meta=meta)
    assert meta.title == " ზღვის ხმა " and meta.author is None


def test_cli_converts_a_file_given_twice_once(sample_pdf: bytes, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(sample_pdf)
    result = CliRunner().invoke(app, ["convert", str(pdf), str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert result.output.count("✓") == 1


def crash_on_bad(task: object) -> object:
    """Stands in for the converter in a worker: dies hard on bad.pdf."""
    import os

    from geo_pdf2epub.cli import _Done, _Task

    assert isinstance(task, _Task)
    if task.source.name == "bad.pdf":
        os._exit(1)
    return _Done(task)


def test_a_crashing_worker_fails_only_its_own_book(tmp_path: Path) -> None:
    from geo_pdf2epub.cli import _run, _Task
    from geo_pdf2epub.metadata import Metadata

    names = ["a.pdf", "bad.pdf", "c.pdf", "d.pdf"]
    tasks = [
        _Task(tmp_path / n, tmp_path / f"{n}.epub", Metadata(), False, "ka", 0, True, True)
        for n in names
    ]
    done = {d.task.source.name: d.error for d in _run(tasks, 2, work=crash_on_bad)}  # type: ignore[arg-type]
    assert set(done) == set(names)
    assert done["bad.pdf"] is not None and "crashed" in done["bad.pdf"]
    assert all(done[n] is None for n in names if n != "bad.pdf")


def test_epub_has_accessibility_metadata(sample_pdf: bytes) -> None:
    for images in (True, False):
        result = convert(sample_pdf, title="t", images=images)
        with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
            opf = z.read("EPUB/content.opf").decode()
            has_pictures = any("/images/" in n for n in z.namelist())
        assert '<meta property="schema:accessMode">textual</meta>' in opf
        assert '<meta property="schema:accessibilityHazard">none</meta>' in opf
        assert '<meta property="schema:accessibilityFeature">tableOfContents</meta>' in opf
        sufficient = "textual,visual" if has_pictures else "textual"
        assert f'<meta property="schema:accessModeSufficient">{sufficient}</meta>' in opf
        assert ("სურათებს ტექსტური აღწერა არ აქვს" in opf) == has_pictures


def test_cli_says_picture_options_dont_apply_to_json(sample_pdf: bytes, tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(sample_pdf)
    runner = CliRunner()
    lines_json = tmp_path / "book.json"
    assert runner.invoke(app, ["lines", str(pdf), "--json", str(lines_json)]).exit_code == 0
    result = runner.invoke(app, ["convert", str(lines_json), "--no-images", "--cover-page", "2"])
    assert result.exit_code == 0, result.output
    assert "--cover-page, --no-images ignored for JSON input" in plain_output(result.output)
    quiet = runner.invoke(app, ["convert", str(lines_json)])
    assert "ignored" not in quiet.output


def test_cli_no_typography_keeps_punctuation_as_typed(tmp_path: Path) -> None:
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(_pdf(*["some text _ more text " * 5] * 2))
    runner = CliRunner()
    for flag, expected in (([], "text – more"), (["--no-typography"], "text _ more")):
        out = tmp_path / "book.epub"
        result = runner.invoke(app, ["convert", str(pdf), "--no-cover", "-o", str(out), *flag])
        assert result.exit_code == 0, result.output
        with zipfile.ZipFile(out) as z:
            assert expected in all_chapters(z)


def test_version_is_the_installed_one() -> None:
    from importlib.metadata import version

    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output == f"geo-pdf2epub {version('geo-pdf2epub')}\n"
