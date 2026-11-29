"""Command-line interface. The only module that reads or writes files."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from . import extract, pipeline
from .metadata import Metadata
from .models import BOLD_OFF, BOLD_ON, ITALIC_OFF, ITALIC_ON, RawLine, lines_from_json, lines_to_json
from .report import format_report

app = typer.Typer(no_args_is_help=True, help="Convert Georgian PDFs to clean EPUBs.")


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
    typer.echo(format_lines(raw))
    if json_out:
        json_out.write_text(lines_to_json(raw), encoding="utf-8")
        typer.echo(f"\nSaved {len(raw)} lines to {json_out}", err=True)


@app.command()
def convert(
    source: Annotated[
        Path,
        typer.Argument(
            exists=True, dir_okay=False, help="A PDF, or a JSON file from `lines --json`."
        ),
    ],
    output: Annotated[Path | None, typer.Option("--output", "-o")] = None,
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
        typer.Option(help="Publication date: 2024 or 2024-03-30.", rich_help_panel="Metadata"),
    ] = None,
    isbn: Annotated[
        str | None,
        typer.Option(
            help="Default: an ISBN printed in the book. Becomes the book's identifier; "
            "without one, a stable id is made from author and title.",
            rich_help_panel="Metadata",
        ),
    ] = None,
    description: Annotated[str | None, typer.Option(rich_help_panel="Metadata")] = None,
    cover_page: Annotated[
        int, typer.Option(help="1-based page rendered as the cover.")
    ] = 1,
    no_cover: Annotated[bool, typer.Option("--no-cover")] = False,
    no_images: Annotated[
        bool, typer.Option("--no-images", help="Leave the pictures out.")
    ] = False,
) -> None:
    """Convert to EPUB and write a report of uncertain decisions.

    Metadata you don't pass is filled in from the title page and the file
    name; the report says where each value came from.
    """
    output = output or source.with_suffix(".epub")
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

    if source.suffix.lower() == ".json":
        result = pipeline.convert_lines(
            lines_from_json(source.read_text(encoding="utf-8")),
            meta=meta,
            filename=source.stem,
        )
    else:
        result = pipeline.convert(
            source.read_bytes(),
            meta=meta,
            filename=source.stem,
            cover_page=None if no_cover else cover_page - 1,
            images=not no_images,
        )

    output.write_bytes(result.epub)
    report_path = output.with_suffix(".report.txt")
    report_path.write_text(format_report(result.notes), encoding="utf-8")
    typer.echo(f"Wrote {output} ({len(result.notes)} notes in {report_path})")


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
