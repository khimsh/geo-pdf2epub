# geo-pdf2epub

Convert Georgian PDFs (with proper Unicode text) into clean EPUBs: join lines
into paragraphs, undo line-break hyphenation without breaking real hyphenated
words like `ნელ-ნელა`, and drop headers, footers and page numbers.

## Usage

```bash
uv run geo-pdf2epub lines book.pdf -p 12            # inspect lines on page 12
uv run geo-pdf2epub lines book.pdf --json book.json # save lines for tests
uv run geo-pdf2epub convert book.pdf --author "..." # -> book.epub + book.report.txt
uv run geo-pdf2epub convert book.json               # convert saved lines, no PDF needed
```

Options for `convert`: `--title`, `--author`, `--cover-page N` (default 1), `--no-cover`, `-o out.epub`.

## Development

```bash
uv run pytest        # tests (builds a small Georgian sample PDF on the fly)
uv run mypy          # type check (strict)
uv run python tests/sample_pdf.py   # write samples/sample.pdf to play with
```

PDFs, EPUBs and `samples/` are git-ignored, so don't commit copyrighted books.
After an intended output change, update snapshots with `uv run pytest --snapshot-update`.

## Pipeline

```
PDF → extract.py      RawLine (text, position, font size)
    → clean.py        drop headers / footers / page numbers
    → footnotes.py    move footnotes out, link their markers
    → paragraphs.py   join lines (+ hyphens.py: dehyphenate,
                      quotes.py: epigraphs, verse, attributions)
    → chapters.py     split into chapters at headings
    → epub.py         EPUB bytes (+ cover)
every stage returns Notes → report.py → book.report.txt
```

Stages are pure functions (data in, data out). Only `cli.py` touches files and
only `extract.py` imports PyMuPDF.

## Milestones

1. ~~Print lines with position and font size~~ (`lines` command)
2. ~~Save lines as JSON~~ (`lines --json`)
3. ~~Remove headers, footers, page numbers (`clean.py`)~~
4. ~~Join lines into paragraphs, incl. dialogue lines starting with `—` (`paragraphs.py`)~~
5. ~~Dehyphenate using word counts from the whole book, with report notes~~
   - ~~Footnotes become EPUB popups (`footnotes.py`)~~
6. ~~Detect chapters (`chapters.py`)~~
7. ~~Pass [EPUBCheck](https://www.w3.org/publishing/epubcheck/) on real books~~ (`brew install epubcheck`; `tests/test_epubcheck.py` runs it when installed)
