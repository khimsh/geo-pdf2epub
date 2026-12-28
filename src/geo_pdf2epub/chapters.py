"""Split paragraphs into chapters (milestone 6)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace

from .bookmarks import norm
from .messages import note
from .models import (
    FOOTNOTE_REF,
    Chapter,
    Footnote,
    Note,
    NoteKind,
    Paragraph,
    ParagraphKind,
    footnote_ref,
    is_chapter_text,
    plain,
    without_bold,
)

def _chapter_size(headings: list[Paragraph]) -> float | None:
    """The heading font size that repeats most: the chapter level.

    A size seen only once is a title page or a one-off, not a chapter level.
    Ties go to the larger size (chapters outrank sections).
    """
    sizes = Counter(round(p.font_size, 1) for p in headings)
    repeated = [(n, size) for size, n in sizes.items() if n >= 2]
    return max(repeated)[1] if repeated else None


# A title has a word in it, or is a bare number: "ბაღი", "IV", "12.".
_WORD = re.compile(r"[^\W\d_]{2,}")
_NUMERAL = re.compile(r"\W*(?:\d{1,3}|[IVXLC]+)\W*")
# A chapter's number without its title: "5. თავი", "თავი V".
_BARE = re.compile(r"\W*(?:(?:\d{1,3}|[IVXLC]+|თავი|ნაწილი)\W*)+")
# A heading repeated this often is a label inside chapters ("სავარჯიშოები").
_LABEL_TIMES = 3
# This many chapters found by size alone, half of them this short (letters),
# are not chapters.
_MANY = 20
_SHORT = 150


def _has_words(text: str) -> bool:
    text = FOOTNOTE_REF.sub("", plain(text))
    if _WORD.search(text) is not None:
        return True
    return re.fullmatch(r"[^\W\d_]", text.strip()) is not None or (
        _NUMERAL.fullmatch(text) is not None and re.search(r"[()\[\]{}=+]", text) is None
    )


def _lead(text: str) -> str:
    """What a heading opens with: "განსაზღვრება. ორ რიცხვს..." is headed
    "განსაზღვრება". The whole heading if that has no word ("§3.")."""
    first = re.split(r"[.:]", plain(text), maxsplit=1)[0]
    return norm(first if _WORD.search(first) else text)


def _labels(headings: list[Paragraph]) -> dict[str, int]:
    """What headings open with too often to be chapters, and how often.

    Numbers repeat in every part, and so do titles like "თავი I" and
    "მოქმედება პირველი": those are chapters all the same.
    """
    times = Counter(
        _lead(p.text)
        for p in headings
        if not _NUMERAL.fullmatch(plain(p.text)) and _rank(plain(p.text)) is None
    )
    return {title: n for title, n in times.items() if title and n >= _LABEL_TIMES}


def _too_short(paragraphs: list[Paragraph], size: float) -> int:
    """How many chapters headings of `size` would make, if too short to be real."""
    lengths: list[int] = []
    for p in paragraphs:
        if p.kind == ParagraphKind.HEADING and abs(p.font_size - size) < 0.3:
            lengths.append(0)
        elif lengths:
            lengths[-1] += len(plain(p.text))
    filled = sorted(n for n in lengths if n)
    if len(filled) >= _MANY and filled[len(filled) // 2] < _SHORT:
        return len(lengths)
    return 0


# Title words by depth: a book holds parts (or a play acts), which hold
# chapters (or scenes). "მოქმედება მეორე", "პირველი სურათი".
_RANKS = (
    re.compile(r"წიგნი"),
    re.compile(r"ნაწილი|მოქმედება|აქტი"),
    re.compile(r"თავი|სურათი|სცენა|სანახავი"),
)


def _rank(title: str) -> int | None:
    """Depth by the title's word: 0 book, 1 part or act, 2 chapter or scene."""
    if not is_chapter_text(title.split(".")[0]):
        return None
    head = " ".join(title.split()[:2])
    return next((r for r, pattern in enumerate(_RANKS) if pattern.search(head)), None)


@dataclass(frozen=True, slots=True)
class _Key:
    bookmark: int | None  # bookmark level, if the title is bookmarked
    rank: int | None  # depth by title word (`_rank`)


def _levels(keys: list[_Key]) -> list[int]:
    """Table-of-contents levels (1 = top) for chapters in order.

    Bookmark levels and title words are put on one scale: where bookmarked
    titles have a title word too, the most common difference lines them up
    (a play's "მოქმედება პირველი" is a level-2 bookmark, so its scenes go
    to 3). A title with neither sits with the last titled chapter before
    it. Then a chapter nests under the nearest earlier one that is higher.
    """
    shifts = Counter(k.bookmark - k.rank for k in keys if k.bookmark is not None and k.rank is not None)
    shift = shifts.most_common(1)[0][0] if shifts else 0
    depth: list[float | None] = [
        k.bookmark if k.bookmark is not None else (k.rank + shift if k.rank is not None else None)
        for k in keys
    ]
    known = [d for d in depth if d is not None]
    last = min(known) if known else 0.0
    filled: list[float] = []
    for d, k in zip(depth, keys):
        if d is None:
            d = last
        elif k.bookmark is None:
            last = d  # a titled chapter; untitled ones after it sit beside it
        filled.append(d)
    out: list[int] = []
    stack: list[float] = []
    for d in filled:
        while stack and stack[-1] >= d:
            stack.pop()
        stack.append(d)
        out.append(len(stack))
    return out


def split_chapters(
    paragraphs: list[Paragraph],
    default_title: str,
    footnotes: list[Footnote] | None = None,
    bookmark_levels: Mapping[str, int] | None = None,
    listed: Mapping[tuple[int, str], int] | None = None,
) -> tuple[list[Chapter], list[Note]]:
    """Group paragraphs under chapter headings.

    A HEADING paragraph starts a chapter when it has the chapter font size
    (see `_chapter_size`), chapter-like text ("თავი I"), or is a title in
    `bookmark_levels` (title -> bookmark level). Other headings
    stay inside their chapter, except a subtitle right under the chapter
    heading, which joins its title ("თავი I. ბოცვრის სოროში"). Paragraphs
    before the first chapter (a title page, a dedication) become an opening
    section named `default_title`. Scene breaks right after a heading are
    dropped. Each chapter gets its level in the table of contents (see
    `_levels`); an act right before its first scene is an empty chapter.

    Size alone is a guess, so it is checked: a heading needs words or a
    number, one that keeps repeating is a label inside chapters, and very
    many very short chapters are none at all. When the book's own table of
    contents names the chapters (`listed`: page and title -> level), size
    isn't used, and their titles are complete: no subtitle joins them. A
    chapter that is only a number so far ("თავი 5") takes such a title.
    """
    notes: list[Note] = []
    wordless = [p for p in paragraphs if p.kind == ParagraphKind.HEADING and not _has_words(p.text)]
    if wordless:
        first = plain(wordless[0].text)
        notes.append(
            note(wordless[0].page, NoteKind.HEADING, "heading.no_words", first, n=len(wordless))
        )
        gone = set(map(id, wordless))
        paragraphs = [
            replace(p, kind=ParagraphKind.TEXT) if id(p) in gone else p for p in paragraphs
        ]
    headings = [p for p in paragraphs if p.kind == ParagraphKind.HEADING]
    labels = _labels(headings)
    level = None if listed is not None else _chapter_size([p for p in headings if _lead(p.text) not in labels])
    if level is not None and (n := _too_short(paragraphs, level)):
        notes.append(note(headings[0].page, NoteKind.HEADING, "chapter.too_many", "", n=n))
        level = None
    marked = {norm(t): lv for t, lv in (bookmark_levels or {}).items()}
    told: set[str] = set()  # labels already reported
    split_numbers = {  # "4" with "თავი" on a line of its own below it
        id(a)
        for a, b in zip(paragraphs, paragraphs[1:])
        if a.kind == b.kind == ParagraphKind.HEADING
        and _NUMERAL.fullmatch(plain(a.text))
        and re.fullmatch(r"\W*(?:თავი|ნაწილი)\W*", plain(b.text))
    }

    def listed_level(p: Paragraph) -> int | None:
        return (listed or {}).get((p.page, norm(p.text)))

    def starts_chapter(p: Paragraph) -> bool:
        if p.kind != ParagraphKind.HEADING:
            return False
        by_size = level is not None and abs(p.font_size - level) < 0.3
        by_text = is_chapter_text(p.text) or norm(p.text) in marked
        if listed is not None:  # a number alone, or a title seen again, isn't in the list
            by_text = listed_level(p) is not None or (
                is_chapter_text(p.text)
                and (not _NUMERAL.fullmatch(plain(p.text)) or id(p) in split_numbers)
            )
        if by_size and not by_text and (title := _lead(p.text)) in labels:
            if title not in told:
                told.add(title)
                notes.append(
                    note(p.page, NoteKind.HEADING, "chapter.label", title, n=labels[title])
                )
            return False
        if by_size and not by_text:
            notes.append(
                note(p.page, NoteKind.HEADING, "chapter.by_size", plain(p.text), size=level)
            )
        return by_size or by_text

    chapters: list[Chapter] = []
    keys: list[_Key] = []  # how deep each chapter sits, from bookmarks and title words
    front: list[Paragraph] = []
    complete = False  # the last chapter's title is a whole one from `listed`
    for p in paragraphs:
        # The title for the table of contents: no footnote marks ("ბაღი71").
        text = " ".join(FOOTNOTE_REF.sub("", plain(p.text)).split())
        styled = " ".join(without_bold(p.text).split())
        current = chapters[-1].paragraphs if chapters else front
        if p.kind == ParagraphKind.HEADING and (depth := listed_level(p)) is not None:
            if chapters and not current and _BARE.fullmatch(chapters[-1].title):
                chapters[-1].title = f"{chapters[-1].title.rstrip('.')}. {text}"
                chapters[-1].heading = f"{chapters[-1].heading.rstrip('.')}. {styled}"
                keys[-1] = _Key(depth, None)
            else:
                chapters.append(Chapter(title=text, heading=styled))
                keys.append(_Key(depth, None))
            complete = True
            continue
        if p.kind == ParagraphKind.HEADING and chapters and not current:
            # The rest of a bookmarked title printed on two lines: "რომეო" /
            # "და ჯულიეტა" for the bookmark "რომეო და ჯულიეტა".
            joined = norm(f"{chapters[-1].title} {text}")
            if any(t == joined or t.startswith(joined + " ") for t in marked):
                chapters[-1].title = f"{chapters[-1].title} {text}"
                chapters[-1].heading = f"{chapters[-1].heading} {styled}"
                keys[-1] = _Key(marked.get(joined, keys[-1].bookmark), keys[-1].rank)
                continue
        subtitle = (
            p.kind == ParagraphKind.HEADING
            and chapters
            and not current
            and not complete
            and not is_chapter_text(text)
            and norm(text) not in marked
        )
        if subtitle:
            chapters[-1].title = f"{chapters[-1].title.rstrip('.')}. {text}"
            chapters[-1].heading = f"{chapters[-1].heading.rstrip('.')}. {styled}"
            continue
        if starts_chapter(p):
            chapters.append(Chapter(title=text, heading=styled))
            keys.append(_Key(marked.get(norm(text)), _rank(text)))
            complete = False
            continue
        if p.kind == ParagraphKind.SCENE_BREAK and not current:
            continue  # nothing to separate yet
        if p.kind == ParagraphKind.HEADING:
            notes.append(
                note(
                    p.page,
                    NoteKind.HEADING,
                    "heading.in_chapter" if chapters else "heading.in_opening",
                    plain(p.text),
                )
            )
        current.append(p)

    if not chapters:
        if paragraphs:
            notes.append(
                note(paragraphs[0].page, NoteKind.HEADING, "chapters.none", default_title)
            )
        chapters = [Chapter(title=default_title, paragraphs=front)]
    else:
        for chapter, lv in zip(chapters, _levels(keys)):
            chapter.level = lv
        if front:
            chapters.insert(0, Chapter(title=default_title, paragraphs=front))

    attach_footnotes(chapters, footnotes or [])
    return chapters, notes


def attach_footnotes(chapters: list[Chapter], footnotes: list[Footnote]) -> None:
    """Give each chapter the footnotes referenced in it (orphans go last)."""
    if not chapters:
        return
    # A heading can carry a mark too: a play's scene location with its note.
    texts = ["\n".join([ch.heading or "", *(p.text for p in ch.paragraphs)]) for ch in chapters]
    for fn in footnotes:
        ref = footnote_ref(fn.id)
        owner = next((ch for ch, t in zip(chapters, texts) if ref in t), chapters[-1])
        owner.footnotes.append(fn)
