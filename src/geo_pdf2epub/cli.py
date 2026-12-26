"""Command-line interface. The only module that reads or writes files."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from enum import StrEnum
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import typer

from . import extract, pipeline
from .metadata import Metadata, valid_isbn
from .models import BOLD_OFF, BOLD_ON, ITALIC_OFF, ITALIC_ON, RawLine, lines_from_json, lines_to_json
from .report import format_report

class ReportLang(StrEnum):
    KA = "ka"
    EN = "en"


app = typer.Typer(no_args_is_help=True, help="Convert Georgian PDFs to clean EPUBs.")


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"geo-pdf2epub {version('geo-pdf2epub')}")
        raise typer.Exit()


@app.callback()
def _main(
    _version: Annotated[
        bool,
        typer.Option("--version", callback=_show_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    """Convert Georgian PDFs to clean EPUBs."""


@app.command()
def lines(
    pdf: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    page: Annotated[
        list[int] | None,
        typer.Option("--page", "-p", help="1-based page number; repeat for several."),
    ] = None,
    json_out: Annotated[
        Path | None,
        typer.Option("--json", help="Also save the lines as JSON (for tests)."),
    ] = None,
) -> None:
    """Show extracted lines with their position and font size."""
    pages = [p - 1 for p in page] if page else None
    try:
        raw = extract.extract_lines(pdf.read_bytes(), pages)
    except IndexError:
        raise typer.BadParameter("page number out of range", param_hint="--page")
    except extract.PdfError as exc:
        typer.echo(f"✗ {pdf}: {exc}", err=True)
        raise typer.Exit(1)
    typer.echo(format_lines(raw))
    if json_out:
        json_out.write_text(lines_to_json(raw), encoding="utf-8")
        typer.echo(f"\nSaved {len(raw)} lines to {json_out}", err=True)


@app.command()
def convert(
    sources: Annotated[
        list[Path],
        typer.Argument(
            exists=True,
            help="PDFs, folders of PDFs, or JSON files from `lines --json`.",
            show_default=False,
        ),
    ],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            help="FILE.epub for one book, or a folder for the EPUBs. "
            "Default: next to each PDF.",
        ),
    ] = None,
    report: Annotated[
        bool,
        typer.Option(
            "--report",
            help="Also save the uncertain decisions as NAME.report.txt next to each EPUB.",
        ),
    ] = False,
    review: Annotated[
        bool,
        typer.Option(
            "--review",
            help="Also save NAME.review.html next to each EPUB: every uncertain "
            "decision with the PDF lines and the EPUB text side by side.",
        ),
    ] = False,
    report_lang: Annotated[
        ReportLang,
        typer.Option(
            "--report-lang", help="Language of the report and review page: Georgian or English."
        ),
    ] = ReportLang.KA,
    jobs: Annotated[
        int,
        typer.Option(
            "--jobs", "-j", min=0, help="Books converted at once. Default: one per CPU."
        ),
    ] = 0,
    title: Annotated[
        str | None,
        typer.Option(
            help="Default: the largest line on the title page, else the title part "
            "of an 'Author - Title.pdf' file name.",
            rich_help_panel="Metadata",
        ),
    ] = None,
    author: Annotated[
        str | None,
        typer.Option(
            help="Default: the other name in 'Author - Title.pdf' (the part that "
            "isn't the title), else the title page's second-largest line. Name "
            "files 'Author - Title.pdf' or pass this to be sure.",
            rich_help_panel="Metadata",
        ),
    ] = None,
    translator: Annotated[
        str | None,
        typer.Option(
            help="Default: from 'თარგმნა …' or 'მთარგმნელი: …' on the first pages.",
            rich_help_panel="Metadata",
        ),
    ] = None,
    illustrator: Annotated[
        str | None,
        typer.Option(
            help="Default: from 'ილუსტრატორი: …' or 'დაასურათა …' on the first pages.",
            rich_help_panel="Metadata",
        ),
    ] = None,
    digitizer: Annotated[
        str | None,
        typer.Option(
            help="Who made the digital file. Default: from 'ციფრულ ფაილზე იმუშავა …' "
            "on the first pages, else the PDF's Author field.",
            rich_help_panel="Metadata",
        ),
    ] = None,
    publisher: Annotated[str | None, typer.Option(rich_help_panel="Metadata")] = None,
    date: Annotated[
        str | None,
        typer.Option(
            help="Publication date: 2024, 2024-03 or 2024-03-30.",
            rich_help_panel="Metadata",
            callback=_check_date,
        ),
    ] = None,
    isbn: Annotated[
        str | None,
        typer.Option(
            help="Default: an ISBN printed in the book. Becomes the book's identifier; "
            "without one, a stable id is made from author and title.",
            rich_help_panel="Metadata",
            callback=_check_isbn,
        ),
    ] = None,
    description: Annotated[str | None, typer.Option(rich_help_panel="Metadata")] = None,
    cover_page: Annotated[
        int, typer.Option(min=1, help="1-based page rendered as the cover.")
    ] = 1,
    no_cover: Annotated[bool, typer.Option("--no-cover")] = False,
    no_images: Annotated[
        bool, typer.Option("--no-images", help="Leave the pictures out.")
    ] = False,
    no_title_page: Annotated[
        bool,
        typer.Option(
            "--no-title-page",
            help="Keep the PDF's title page instead of making one from the metadata.",
        ),
    ] = False,
    no_typography: Annotated[
        bool,
        typer.Option(
            "--no-typography",
            help="Keep punctuation as typed: don't turn _ into –, straight quotes "
            "into „…“, or fix dash and space slips.",
        ),
    ] = False,
) -> None:
    """Convert PDFs to EPUB.

    Give one book or many: files, or folders whose PDFs are all converted.
    Metadata you don't pass is filled in from the title page and the file
    name; with --report, the report says where each value came from.
    """
    books = _find_books(sources)
    picture_options = [
        name
        for name, given in (
            ("--cover-page", cover_page != 1),
            ("--no-cover", no_cover),
            ("--no-images", no_images),
        )
        if given
    ]
    if picture_options and any(b.suffix.lower() == ".json" for b in books):
        # Lines from `lines --json` carry text only: no pages to render.
        typer.echo(
            f"Note: {', '.join(picture_options)} ignored for JSON input "
            "(it has no cover or pictures).",
            err=True,
        )
    if len(books) > 1:
        for name, value in (
            ("--title", title),
            ("--author", author),
            ("--isbn", isbn),
            ("--description", description),
        ):
            if value:
                raise typer.BadParameter(f"{name} is for one book; {len(books)} were given")
    meta = Metadata(
        title=title,
        author=author,
        translator=translator,
        illustrator=illustrator,
        digitizer=digitizer,
        publisher=publisher,
        date=date,
        isbn=isbn,
        description=description,
    )
    tasks = [
        _Task(
            source=book,
            output=out,
            meta=meta,
            report=report,
            review=review,
            report_lang=report_lang.value,
            cover_page=None if no_cover else cover_page - 1,
            images=not no_images,
            title_page=not no_title_page,
            typography=not no_typography,
        )
        for book, out in zip(books, _outputs(books, output))
    ]

    done: list[_Done] = []
    for result in _run(tasks, jobs):
        _echo_done(result)
        done.append(result)

    failed = sum(1 for d in done if d.error)
    if len(done) > 1:
        typer.echo(f"\nConverted {len(done) - failed} of {len(done)} books.")
    if not (report or review) and any(d.notes for d in done if not d.error):
        typer.echo(
            "Add --review to see the notes to check next to the PDF "
            "(or --report for a text file)."
        )
    if failed:
        raise typer.Exit(1)


_DATE = re.compile(r"\d{4}(?:-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?)?")


def _check_date(value: str | None) -> str | None:
    """A date as EPUB wants it (W3C format): 2024, 2024-03 or 2024-03-30."""
    if value is not None and not _DATE.fullmatch(value.strip()):
        raise typer.BadParameter(f"{value!r}: write it as 2024, 2024-03 or 2024-03-30")
    return value.strip() if value else value


def _check_isbn(value: str | None) -> str | None:
    """An ISBN-10 or ISBN-13 whose check digit is right: it becomes the book's id."""
    if value is not None and not valid_isbn(value):
        raise typer.BadParameter(f"{value!r} is not a valid ISBN (check the digits)")
    return value


def _run(
    tasks: list[_Task], jobs: int, work: Callable[[_Task], _Done] | None = None
) -> Iterator[_Done]:
    """Results as books finish; several books in parallel processes.

    A worker that dies (MuPDF can crash on a damaged PDF) breaks the whole
    pool, failing every book still in it. Those books are tried again one
    at a time, each in a process of its own, so only the one that crashes
    fails. `work` is for tests.
    """
    work = work or _convert_one
    if len(tasks) == 1:
        yield work(tasks[0])
        return
    workers = min(jobs or os.cpu_count() or 1, len(tasks))
    again: list[_Task] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(work, task): task for task in tasks}
        for future in as_completed(futures):
            try:
                yield future.result()
            except BrokenProcessPool:
                again.append(futures[future])
    for task in sorted(again, key=tasks.index):
        with ProcessPoolExecutor(max_workers=1) as alone:
            try:
                yield alone.submit(work, task).result()
            except BrokenProcessPool:
                yield _Done(task, error="the converter crashed on this file (a damaged PDF?)")


def _find_books(sources: list[Path]) -> list[Path]:
    """The files to convert: files as given, folders by their PDFs."""
    books: list[Path] = []
    for source in sources:
        if source.is_dir():
            found = sorted(p for p in source.iterdir() if p.suffix.lower() == ".pdf")
            if not found:
                raise typer.BadParameter(f"no PDFs in {source}")
            books += found
        else:
            books.append(source)
    # A file given twice (or also inside a given folder) is converted once:
    # two workers writing one EPUB would race.
    unique: dict[Path, Path] = {}
    for book in books:
        unique.setdefault(book.resolve(), book)
    return list(unique.values())


def _outputs(books: list[Path], output: Path | None) -> list[Path]:
    """Where each EPUB goes: next to its PDF, at -o FILE.epub, or in -o FOLDER."""
    if output is None:
        return [b.with_suffix(".epub") for b in books]
    if output.suffix.lower() == ".epub":
        if len(books) > 1:
            raise typer.BadParameter(
                "a FILE.epub is for one book; give a folder for several", param_hint="--output"
            )
        return [output]
    outs = [output / f"{b.stem}.epub" for b in books]
    if len(set(outs)) < len(outs):
        raise typer.BadParameter("two books have the same file name", param_hint="--output")
    output.mkdir(parents=True, exist_ok=True)
    return outs


@dataclass(frozen=True, slots=True)
class _Task:
    source: Path
    output: Path
    meta: Metadata
    report: bool
    report_lang: str
    cover_page: int | None
    images: bool
    title_page: bool
    typography: bool = True
    review: bool = False


@dataclass(frozen=True, slots=True)
class _Done:
    task: _Task
    notes: int = 0
    error: str | None = None
    warnings: tuple[str, ...] = ()  # notes worth printing, not just reporting


def _convert_one(task: _Task) -> _Done:
    """Convert one book and write its files. Runs in a worker process."""
    try:
        pdf: bytes | None = None
        if task.source.suffix.lower() == ".json":
            result = pipeline.convert_lines(
                lines_from_json(task.source.read_text(encoding="utf-8")),
                meta=task.meta,
                filename=task.source.stem,
                title_page=task.title_page,
                typography=task.typography,
            )
        else:
            pdf = task.source.read_bytes()
            result = pipeline.convert(
                pdf,
                meta=task.meta,
                filename=task.source.stem,
                cover_page=task.cover_page,
                images=task.images,
                title_page=task.title_page,
                typography=task.typography,
            )
        task.output.write_bytes(result.epub)
        if task.report:
            task.output.with_suffix(".report.txt").write_text(
                format_report(result.notes, task.report_lang), encoding="utf-8"
            )
        if task.review:
            task.output.with_suffix(".review.html").write_text(
                pipeline.review(result, pdf, task.report_lang), encoding="utf-8"
            )
    except extract.PdfError as exc:  # explained for the user, no type name needed
        return _Done(task, error=str(exc))
    except Exception as exc:  # one broken PDF shouldn't stop a batch
        return _Done(task, error=f"{type(exc).__name__}: {exc}")
    warnings = tuple(n.decision for n in result.notes if n.key in _WARN)
    return _Done(task, notes=len(result.notes), warnings=warnings)


# Notes about damage the reader would notice: printed, not only reported.
_WARN = {"text.unmapped", "legacy.unknown"}


def _echo_done(done: _Done) -> None:
    if done.error:
        typer.echo(f"✗ {done.task.source}: {done.error}", err=True)
        return
    files = [
        done.task.output.with_suffix(suffix).name
        for suffix, wanted in ((".review.html", done.task.review), (".report.txt", done.task.report))
        if wanted
    ]
    saved = f" in {' and '.join(files)}" if files else ""
    count = f"{done.notes} note" + ("" if done.notes == 1 else "s")
    typer.echo(f"✓ {done.task.output} ({count}{saved})")
    for warning in done.warnings:
        typer.echo(f"  ! {warning}", err=True)


# Style markers shown Markdown-style in `lines` output.
_SHOW_STYLES = str.maketrans({BOLD_ON: "**", BOLD_OFF: "**", ITALIC_ON: "_", ITALIC_OFF: "_"})


def format_lines(raw: list[RawLine]) -> str:
    header = f"{'page':>4} {'y0':>6} {'x0':>6} {'x1':>6} {'size':>5} {'BI':2}  text"
    rows = [header]
    for line in raw:
        style = ("B" if line.bold else "-") + ("I" if line.italic else "-")
        rows.append(
            f"{line.page + 1:>4} {line.y0:>6.1f} {line.x0:>6.1f} {line.x1:>6.1f} "
            f"{line.font_size:>5.1f} {style}  {line.text.translate(_SHOW_STYLES)}"
        )
    return "\n".join(rows)
