# geo-pdf2epub

Convert Georgian PDFs (with real Unicode text) into clean, valid EPUBs.

PDF books are laid out for paper: every line ends with a hard break, words are
hyphenated across lines, and each page repeats headers and page numbers.
geo-pdf2epub undoes that layout:

- **Paragraphs**: lines are joined into paragraphs using indents, short last
  lines and dialogue dashes (`–`, `—`)
- **Hyphenation**: words split across lines are rejoined (`არასო-` / `დეს` → `არასოდეს`),
  while real hyphenated words stay intact (`ნელ-ნელა`, `ერთ-ერთი`, `სამხრეთ-აღმოსავლეთით`).
  The book itself serves as the dictionary.
- **Page furniture**: running headers and footers and page numbers are removed
- **Footnotes**: they become EPUB popups linked from their markers
- **Chapters**: chapters come from the headings (`თავი I`, …), with a table of contents
- **Scene breaks**: shown as `* * *`
- **Bold and italics**: carried over from the PDF (`<b>Märklin</b>-ის`), detected
  from font flags, font names, or slanted glyphs (the fake italic Word makes
  for fonts without an italic)
- **Epigraphs and poems**: styled as block quotes, with verse line breaks and
  right-aligned attributions
- **Cover**: rendered from the first page
- **Metadata**: title, author and translator are read from the title page
  (`თარგმნა გიორგი ხარაიშვილმა` → translator `გიორგი ხარაიშვილი`), or from a
  file name like `Author - Title.pdf`. The EPUB gets a stable identifier, so
  re-converting a book keeps your reading position.

Every conversion also writes a **report** of the decisions worth checking, so
you can review the result without reading the whole book.

The output passes [EPUBCheck](https://www.w3.org/publishing/epubcheck/).

> Scanned PDFs (images of pages) are not supported: the PDF must contain
> selectable Georgian text. If you can copy text out of it, it will work.

## Setup

### Requirements

- [uv](https://docs.astral.sh/uv/), the Python package manager. It also
  installs the right Python version (3.14) for you.
- Optional: [EPUBCheck](https://www.w3.org/publishing/epubcheck/) to validate
  output (requires Java, which Homebrew installs with it).

Install uv (macOS / Linux):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh     # or: brew install uv
```

On Windows: `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`.

### Option A: install as a command

```bash
uv tool install git+https://github.com/khimsh/geo-pdf2epub
geo-pdf2epub --help
```

Update later with `uv tool upgrade geo-pdf2epub`.

### Option B: run from a clone (for development)

```bash
git clone https://github.com/khimsh/geo-pdf2epub.git
cd geo-pdf2epub
uv sync                       # creates .venv with Python 3.14 and all dependencies
uv run geo-pdf2epub --help
```

In a clone, prefix commands with `uv run` (as in the examples below).

### Optional: EPUBCheck

```bash
brew install epubcheck        # macOS; elsewhere see the EPUBCheck website
```

## Usage

```bash
geo-pdf2epub convert "ავტორი - სათაური.pdf"
```

This writes `ავტორი - სათაური.epub` and `ავტორი - სათაური.report.txt` next
to the PDF. Quote file names that contain spaces. Title and author come from
the PDF's title page, or else from the file name, so most books need no options.

| Option | Meaning |
|---|---|
| `-o out.epub` | Output path (default: PDF name with `.epub`) |
| `--title "…"` | Book title (default: from the title page, else the file name) |
| `--author "…"` | Author (default: from the title page, else `Author - Title.pdf`) |
| `--translator "…"` | Translator (default: from `თარგმნა …` on the title page) |
| `--publisher "…"`, `--date 2024`, `--description "…"` | Extra metadata |
| `--isbn "…"` | ISBN, also used as the book's identifier |
| `--cover-page N` | Page to render as the cover (default: 1). That page is left out of the text. |
| `--no-cover` | No cover image; page 1 stays in the text |

### Checking the result

1. **Read the report** (`book.report.txt`). It lists one line per decision,
   for example:
   ```
   p.2    header_footer  'მკითხველთა ლიგა' -> dropped bottom line from 116 pages (y≈574)
   p.10   footnote       '1, 2, 3, 4, 5 …' -> linked 20 footnotes to their markers
   p.25   hyphen         'ერთ-|ერთი' -> kept: 'ერთ-ერთი' ×14 vs 'ერთერთი' ×0
   p.42   other          '…' -> unindented paragraph at page top: possible scene break, kept as paragraph
   ```
   Page numbers refer to the PDF, so you can compare with the original.
2. **Open the EPUB** in a reader (Apple Books, Calibre, KOReader, …).
3. **Validate** (optional): `epubcheck book.epub`.

### Inspecting a PDF

If a book converts badly, look at what the converter sees: each line's
position and font size, with bold and italic runs shown as `**bold**` and
`_italic_`.

```bash
geo-pdf2epub lines book.pdf -p 12 -p 13       # lines on pages 12 and 13
geo-pdf2epub lines book.pdf --json book.json  # save all lines as JSON
geo-pdf2epub convert book.json                # convert saved lines (no PDF needed)
```

The JSON is useful for bug reports and test fixtures, because it contains the
text without the PDF.

## Known limitations

- Scanned (image-only) PDFs need OCR first.
- Footnotes that continue onto the next page are not supported.
- Poems set in the same type size as the body are treated as normal paragraphs
  (only smaller-type epigraphs and quotes are styled).
- Paragraph detection assumes justified text or indented paragraphs. A book
  with ragged right edges *and* no indents will get too many paragraph breaks.
- Text that is damaged in the PDF itself (lost letters or hyphens at line ends)
  cannot be repaired.

## Development

```bash
uv run pytest                        # tests
uv run mypy                          # type check (strict)
uv run python tests/sample_pdf.py    # write samples/sample.pdf to play with
```

- The tests build a small Georgian sample PDF on the fly. This needs a
  Georgian font (macOS has one built in; on Debian/Ubuntu run
  `apt install fonts-noto-core fonts-dejavu-core`). Without one, those tests
  are skipped.
- `tests/test_epubcheck.py` validates output when `epubcheck` is installed and
  is skipped otherwise.
- After an intended output change, update snapshots with
  `uv run pytest --snapshot-update`.
- PDFs, EPUBs, reports and `samples/` are git-ignored. Keep books there and
  never commit copyrighted books.

### Pipeline

```
PDF → extract.py      RawLine (text, position, font size)
    → clean.py        drop headers / footers / page numbers
    → metadata.py     title, author, translator (title page, file name)
    → footnotes.py    move footnotes out, link their markers
    → paragraphs.py   join lines (+ hyphens.py: dehyphenate,
                      quotes.py: epigraphs, verse, attributions)
    → chapters.py     split into chapters at headings
    → epub.py         EPUB bytes (+ cover)
every stage returns Notes → report.py → book.report.txt
```

Stages are pure functions (data in, data out). Only `cli.py` touches files and
only `extract.py` imports PyMuPDF. Each stage's tunable thresholds are
constants at the top of its module.
