"""Book metadata: title, author, translator, illustrator, digitizer and ISBN.

Sources, strongest first: what the user passed, the file name when it reads
"Author - Title.pdf" (the title page only says which part is the title),
the book's title page, the file name otherwise, and, for the digitizer
only, the PDF's Author field. In books digitized by readers' groups that field holds the
person who made the file, not the author; the PDF's language is often
Word's "en-US", so it isn't used either.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, replace

from .clean import body_font_size
from .messages import note
from .models import PICTURE_FONT, Note, NoteKind, RawLine, plain

# The title page is among the first pages, has large type and little text.
TITLE_PAGE_WITHIN = 3
TITLE_PAGE_MAX_LINES = 10
# Lines this much larger than the body text are title-page headings.
HEADING_SIZE = 1.5
# A title or a name is shorter than this (in words); longer large type is an
# epigraph or a dedication, set big on a page of its own.
TITLE_MAX_WORDS = 15

_LETTER = re.compile(r"[^\W\d_]")

# "როჯერ ზელაზნი - სინათლის მეუფე" (hyphen or dash with spaces around it).
_FILENAME_SPLIT = re.compile(r"\s+[-–—]\s+")
# Credit lines on the first pages. A name is one to four words ending the
# line. Credits come in two forms: a verb with the name in the ergative case
# ("თარგმნა გიორგი ხარაიშვილმა"), or a label, colon and the name as is
# ("მთარგმნელი: ელგუჯა მაღრაძე").
CREDITS_WITHIN = 3  # pages
_NAME = r"((?:\S+\s+){0,3}\S+?)\s*$"
# role -> [(pattern, name is ergative)]
_CREDITS: dict[str, list[tuple[re.Pattern[str], bool]]] = {
    "translator": [
        # "თარგმნა …მა", "ფრანგულიდან თარგმნა მერაბ ფიფიამ"
        (re.compile(r"^(?:\S+\s+)?თარგმნა\s+" + _NAME), True),
        # "მთარგმნელი: …", "თარგმანი: …"
        (re.compile(r"^(?:მთარგმნელი|თარგმანი|თარგმნა)\s*:\s*" + _NAME), False),
    ],
    "illustrator": [
        (re.compile(r"^(?:\S+\s+)?დაასურათა\s+" + _NAME), True),
        (re.compile(r"^(?:ილუსტრატორი|ილუსტრაციები|მხატვარი)\s*:\s*" + _NAME), False),
    ],
    "digitizer": [
        # "ციფრულ ფაილზე იმუშავა ნინი არაბულმა", "ციფრული ფაილი მოამზადა ე. ჩიტაშვილმა"
        (re.compile(r"^ციფრ\w*.*?(?:იმუშავა|მოამზადა|დაამზადა|შექმნა)\s+" + _NAME), True),
        (re.compile(r"^ციფრ\w*(?:\s+\w+)?\s*:\s*" + _NAME), False),
    ],
}
# "ISBN 978-9941-0-0000-0", "ISBN-13: 9789941000000".
_ISBN = re.compile(r"ISBN(?:-1[03])?:?\s*((?:97[89][\s-]?)?(?:\d[\s-]?){9}[\dXx])")


@dataclass(slots=True)
class Metadata:
    title: str | None = None
    author: str | None = None
    translator: str | None = None
    illustrator: str | None = None
    digitizer: str | None = None  # who made the digital file
    publisher: str | None = None
    date: str | None = None  # "2024" or "2024-03-30"
    isbn: str | None = None
    description: str | None = None
    language: str = "ka"

    def identifier(self) -> str:
        """urn:isbn when the ISBN is known, else a uuid stable across re-conversions.

        EPUB requires a non-empty identifier, and readers keep reading
        positions by it, so converting the same book again gives the same one.
        """
        if self.isbn:
            return "urn:isbn:" + _isbn_digits(self.isbn)
        key = f"geo-pdf2epub:{self.author or ''}:{self.title or ''}"
        return f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, key)}"


def _isbn_digits(isbn: str) -> str:
    return re.sub(r"[^0-9X]", "", isbn.upper())


def valid_isbn(isbn: str) -> bool:
    """ISBN-10 or ISBN-13 with a correct check digit."""
    d = _isbn_digits(isbn)
    if len(d) == 13 and d.isdigit():
        return sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(d)) % 10 == 0
    if len(d) == 10 and d[:9].isdigit():
        total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(d))
        return total % 11 == 0
    return False


def nominative(name: str) -> str:
    """Georgian name from the ergative case used in credits.

    Only the surname declines: "გიორგი ხარაიშვილმა" -> "გიორგი ხარაიშვილი",
    "მერაბ ფიფიამ" -> "მერაბ ფიფია", "თამარ კვიჟინაძემ" -> "თამარ კვიჟინაძე".
    """
    *first, last = name.split()
    if last.endswith("მა"):
        last = last[:-2] + "ი"
    elif last.endswith("მ"):
        last = last[:-1]
    return " ".join([*first, last])


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[„“”\"'«».,:;!?]", " ", plain(text)).split()).casefold()


@dataclass(frozen=True, slots=True)
class TitlePage:
    page: int
    headings: list[str]  # large-type lines, largest size first (wrapped lines joined)
    texts: list[str]  # every line on the page, plain

    def mentions(self, name: str) -> bool:
        target = _norm(name)
        return any(target in _norm(t) for t in [*self.headings, *self.texts])


def find_title_page(lines: list[RawLine]) -> TitlePage | None:
    """The first page with large type and little text, among the first pages.

    Words drawn as pictures don't count: they are as often a map's caption
    or a part title ("შუახმელეთის რუკა", "კარი V") as the book's title,
    and their size is only a guess. The file name is safer then.
    """
    if not lines:
        return None
    body = body_font_size(lines)
    pages: dict[int, list[RawLine]] = defaultdict(list)
    for line in lines:
        if plain(line.text).strip() and line.font != PICTURE_FONT:
            pages[line.page].append(line)
    for page in sorted(pages)[:TITLE_PAGE_WITHIN]:
        page_lines = sorted(pages[page], key=lambda ln: ln.y0)
        if len(page_lines) > TITLE_PAGE_MAX_LINES:
            continue
        by_size: dict[float, list[str]] = defaultdict(list)
        for ln in page_lines:
            if ln.font_size >= body + HEADING_SIZE:
                by_size[round(ln.font_size, 1)].append(plain(ln.text).strip())
        # Not a title: an ornament ("* * *") or a passage of text.
        headings = [
            text
            for size in sorted(by_size, reverse=True)
            if (text := " ".join(by_size[size]))
            and _LETTER.search(text)
            and len(text.split()) < TITLE_MAX_WORDS
        ]
        if not headings:
            continue
        return TitlePage(
            page=page,
            headings=headings,
            texts=[plain(ln.text).strip() for ln in page_lines],
        )
    return None


@dataclass(frozen=True, slots=True)
class Credit:
    name: str  # in the nominative case
    line: str  # as printed
    page: int


def is_credit(text: str) -> bool:
    """A translator, illustrator or digitizer credit line."""
    line = " ".join(plain(text).split())
    return any(p.search(line) for patterns in _CREDITS.values() for p, _ in patterns)


def find_credits(lines: list[RawLine]) -> dict[str, Credit]:
    """Translator, illustrator and digitizer from credit lines on the first pages.

    Searched whether or not a title page was found: a title set as a
    picture (WordArt) leaves only the credits as text.
    """
    pages = sorted({ln.page for ln in lines if plain(ln.text).strip()})[:CREDITS_WITHIN]
    found: dict[str, Credit] = {}
    for line in lines:
        if line.page not in pages:
            continue
        text = " ".join(plain(line.text).split())
        for role, patterns in _CREDITS.items():
            for pattern, ergative in patterns:
                if role not in found and (m := pattern.search(text)):
                    name = nominative(m.group(1)) if ergative else m.group(1)
                    found[role] = Credit(name=name, line=text, page=line.page)
    return found


def find_isbn(lines: list[RawLine]) -> tuple[str, int] | None:
    """The first valid ISBN printed in the book, with its page."""
    for line in lines:
        for m in _ISBN.finditer(plain(line.text)):
            if valid_isbn(m.group(1)):
                return re.sub(r"\s+", "-", m.group(1).strip()), line.page
    return None


def resolve(
    lines: list[RawLine],
    given: Metadata,
    filename: str = "",
    pdf_author: str | None = None,
) -> tuple[Metadata, list[Note]]:
    """Fill in missing metadata; values in `given` always win.

    Title: from an "Author - Title" (or "Title - Author") file name, in its
    printed form when the title page's largest line matches; else that
    line, else the file name.
    Author: with the title known, the other name in "Author - Title" (or
    "Title - Author") is the author, and the title page usually confirms
    it; else the title page's second-largest line, else the file name.
    Translator, illustrator and digitizer: their credit lines on the first
    pages; the digitizer else from the PDF's Author field. ISBN: printed in
    the book.
    Each filled-in value gets a Note saying where it came from.
    """
    meta = replace(given)
    notes: list[Note] = []
    tp = find_title_page(lines)
    page = tp.page if tp else 0

    def fill(field: str, value: str | None, source: str, at: int | None = None, **more: object) -> None:
        """Set `field` if still empty; `source` is a key of messages._source."""
        if getattr(meta, field) or not value:
            return
        setattr(meta, field, value)
        if at is not None:
            more["at"] = at + 1
        notes.append(
            note(
                page if at is None else at,
                NoteKind.METADATA,
                "metadata",
                value,
                field=field,
                source=source,
                **more,
            )
        )

    stem = filename.strip()
    parts = [p.strip() for p in _FILENAME_SPLIT.split(stem)] if stem else []
    pair = parts if len(parts) == 2 else None

    # Title: with "Author - Title" in the file name, the file name. A title
    # page set over several lines in several sizes ("ოლივ" / "კიტერიჯი",
    # the author's name on the title's line) can't be split reliably; the
    # title page only says which part is the title ("Title - Author"), and
    # gives its printed form when it matches. Else the title page's largest
    # line. (If one sets the author larger, pass the title; the author then
    # follows from the file name.)
    printed = tp.headings[0] if tp and tp.headings else None
    if pair:
        if printed and _norm(printed) in (_norm(pair[0]), _norm(pair[1])):
            fill("title", printed, "title_page")
        fill("title", pair[1], "file_name")
    fill("title", printed, "title_page")
    if stem:
        fill("title", stem, "file_name")

    # Author: the file-name part that isn't the title.
    if pair and meta.title:
        others = [p for p in pair if _norm(p) != _norm(meta.title)]
        if len(others) == 1:
            other = others[0]
            confirmed = tp is not None and tp.mentions(other)
            fill("author", other, "next_to_title", confirmed=confirmed)
    if tp and len(tp.headings) > 1:
        rest = [h for h in tp.headings if _norm(h) != _norm(meta.title or "")]
        fill("author", rest[0] if rest else None, "title_page")
    if pair:
        fill("author", pair[0], "file_name")

    for role, credit in find_credits(lines).items():
        fill(role, credit.name, "line", at=credit.page, line=credit.line)
    # An email address isn't a name to print in a book, and is personal.
    if pdf_author and "@" not in pdf_author and _norm(pdf_author) != _norm(meta.author or ""):
        fill("digitizer", pdf_author.strip(), "pdf_author")

    if found := find_isbn(lines):
        fill("isbn", found[0], "isbn", at=found[1])
    return meta, notes
