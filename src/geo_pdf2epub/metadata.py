"""Book metadata: title, author and translator from the title page or file name.

The PDF's own metadata is not used: in books like these its "Author" is the
person who digitized the book, and its language is often Word's "en-US".
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, replace

from .clean import body_font_size
from .models import Note, NoteKind, RawLine, plain

# The title page is among the first pages, has large type and little text.
TITLE_PAGE_WITHIN = 3
TITLE_PAGE_MAX_LINES = 10
# Lines this much larger than the body text are title-page headings.
HEADING_SIZE = 1.5

# "როჯერ ზელაზნი - სინათლის მეუფე" (hyphen or dash with spaces around it).
_FILENAME_SPLIT = re.compile(r"\s+[-–—]\s+")
# "თარგმნა გიორგი ხარაიშვილმა", "ფრანგულიდან თარგმნა მერაბ ფიფიამ".
_TRANSLATOR = re.compile(r"თარგმნა\s+(.+?)\s*$")


@dataclass(slots=True)
class Metadata:
    title: str | None = None
    author: str | None = None
    translator: str | None = None
    publisher: str | None = None
    date: str | None = None  # "2024" or "2024-03-30"
    isbn: str | None = None
    description: str | None = None
    language: str = "ka"

    def identifier(self) -> str:
        """urn:isbn if known, else a uuid stable across re-conversions.

        Readers keep reading positions per identifier, so converting the
        same book again must give the same one.
        """
        if self.isbn:
            return "urn:isbn:" + re.sub(r"[^0-9Xx]", "", self.isbn)
        key = f"geo-pdf2epub:{self.author or ''}:{self.title or ''}"
        return f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, key)}"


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
    return " ".join(plain(text).split()).casefold()


@dataclass(frozen=True, slots=True)
class TitlePage:
    page: int
    title: str | None
    author: str | None
    translator: str | None  # as printed, in the ergative case


def find_title_page(lines: list[RawLine]) -> TitlePage | None:
    """The first page with large type and little text, among the first pages.

    Its largest lines are the title (wrapped lines joined), the next size
    the author; a "თარგმნა ..." line names the translator.
    """
    if not lines:
        return None
    body = body_font_size(lines)
    pages: dict[int, list[RawLine]] = defaultdict(list)
    for line in lines:
        if plain(line.text).strip():
            pages[line.page].append(line)
    for page in sorted(pages)[:TITLE_PAGE_WITHIN]:
        page_lines = sorted(pages[page], key=lambda ln: ln.y0)
        if len(page_lines) > TITLE_PAGE_MAX_LINES:
            continue
        by_size: dict[float, list[str]] = defaultdict(list)
        for ln in page_lines:
            if ln.font_size >= body + HEADING_SIZE:
                by_size[round(ln.font_size, 1)].append(plain(ln.text).strip())
        if not by_size:
            continue
        groups = [" ".join(by_size[size]) for size in sorted(by_size, reverse=True)]
        translator = next(
            (
                m.group(1)
                for ln in page_lines
                if (m := _TRANSLATOR.search(plain(ln.text).strip()))
            ),
            None,
        )
        return TitlePage(
            page=page,
            title=groups[0],
            author=groups[1] if len(groups) > 1 else None,
            translator=translator,
        )
    return None


def resolve(
    lines: list[RawLine], given: Metadata, filename: str = ""
) -> tuple[Metadata, list[Note]]:
    """Fill in title, author and translator; what was given always wins.

    Sources, in order: the given values, the title page, the file name
    ("Author - Title.pdf"). Each filled-in value gets a Note saying where it
    came from.
    """
    meta = replace(given)
    notes: list[Note] = []
    tp = find_title_page(lines)
    page = tp.page if tp else 0

    stem = filename.strip()
    parts = _FILENAME_SPLIT.split(stem)
    fn_author, fn_title = (
        (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else (None, stem or None)
    )

    tp_title, tp_author = (tp.title, tp.author) if tp else (None, None)
    # The file name tells which title-page line is which, if sizes misled us.
    if (
        tp_title and tp_author and fn_author and fn_title
        and _norm(tp_title) == _norm(fn_author)
        and _norm(tp_author) == _norm(fn_title)
    ):
        tp_title, tp_author = tp_author, tp_title

    def fill(field: str, candidates: list[tuple[str | None, str]]) -> None:
        if getattr(meta, field):
            return
        for value, source in candidates:
            if value:
                setattr(meta, field, value)
                notes.append(
                    Note(
                        page=page,
                        kind=NoteKind.METADATA,
                        context=value,
                        decision=f"{field} from {source}",
                    )
                )
                return

    fill("title", [(tp_title, "title page"), (fn_title, "file name")])
    fill("author", [(tp_author, "title page"), (fn_author, "file name")])
    if tp and tp.translator:
        source = f"title page ('თარგმნა {tp.translator}')"
        fill("translator", [(nominative(tp.translator), source)])
    return meta, notes
