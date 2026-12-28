"""Plays: speeches, speakers and stage directions.

Plays mark these in many ways. Wilde's "სალომე" sets the speaker in bold
on the speech's first line and stage directions in smaller type; Williams
writes "ბლანში." in plain type and puts directions in parentheses or in
paragraphs of their own; a Shakespeare edition puts "ჰამლეტ:" on its own
line above a speech in verse. So nothing here relies on fonts alone:

- A speaker is a short name starting a line, followed by ".", ":" or "(",
  that starts at least MIN_SPEECHES lines. A book is a play when such
  lines are common. One letter ("ა.") numbers a list, it isn't a name.
- A line starting with a speaker starts a speech; so does a speaker right
  after a closing parenthesis ("...დაეტყობა) ბლანში. რას..."), a typo in
  some books where two speeches run together.
- A speech is prose (lines joined) when its lines run to the margin, and
  verse (line breaks kept) when they're ended on purpose.
- A stage direction is a block wholly in parentheses or in smaller type.
  Where speakers are on the speech's first line, any other paragraph
  after the first speech is a direction too (Williams); where they're on
  a line of their own, other lines belong to the speech (Shakespeare).
- A direction inside a speech never breaks it, in smaller type or not.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from .hyphens import Dehyphenator
from .messages import note
from .models import (
    BOLD_ON,
    SPEAKER_OFF,
    SPEAKER_ON,
    STYLE_CHARS,
    Note,
    NoteKind,
    Paragraph,
    ParagraphKind,
    RawLine,
    is_chapter_text,
    is_scene_mark,
    plain,
)

if TYPE_CHECKING:
    from .paragraphs import Layout

# A speaker starts this many lines, at least.
MIN_SPEECHES = 5
# A book is a play when this share of its lines start with a speaker.
PLAY_SHARE = 0.1
# A speech is verse when this share of its line ends are deliberate.
VERSE_SHARE = 0.6

_WORD = r"[ა-ჰA-Za-z][ა-ჰA-Za-z’'-]*"
# "ბლანში. ...", "ჰამლეტ:", "დედოფალი :", "სალომე (უცქერს...)".
_SPEAKER = re.compile(rf"^\s*({_WORD}(?:\s+{_WORD}){{0,2}})(?:\s*([.:])(?=\s|$)|(?=\s*\())")
# A cast list entry: "ჰეროდე ანტიპა — ტეტრარქი იუდეასი.", "ბლანში – …".
_CAST = re.compile(rf"^\s*({_WORD}(?:\s+{_WORD}){{0,2}})\s*[—–-]\s+\S")
# A speaker right after a direction, inside a line: ") ბლანში. რას".
_AFTER_PARENS = re.compile(rf"\)\s+(?=({_WORD}(?:\s+{_WORD}){{0,2}})\s*[.:]\s)")


def _name(text: str) -> str:
    return " ".join(text.split()).casefold()


@dataclass(frozen=True, slots=True)
class Play:
    speakers: frozenset[str]  # names, casefolded
    main: frozenset[str]  # the speakers with MIN_SPEECHES or more
    own_line: bool  # speakers stand on a line of their own (Shakespeare)
    punct: str  # what follows a speaker's name: "." or ":"

    def speaker(self, text: str) -> tuple[str, str] | None:
        """(speaker with its punctuation, rest of the line), on plain text.

        The name must be a known speaker followed by the play's punctuation
        or by a direction: "ბლანში.", "ბლანში (…)", "ჰამლეტ:". A cast list's
        "ასისთავი." in a play whose speakers take ":" isn't a speech.
        """
        m = _SPEAKER.match(text)
        if m is None or _name(m.group(1)) not in self.speakers:
            return None
        if m.group(2) and m.group(2) != self.punct:
            return None
        return text[: m.end()].strip(), text[m.end() :].strip()


@dataclass(slots=True)
class _Seen:
    """How a candidate name was used at paragraph starts."""

    count: int = 0
    bold: int = 0  # set in bold
    alone: int = 0  # on a line of its own
    punct: Counter[str] = field(default_factory=Counter)


def detect(lines: list[RawLine], ended: Callable[[int], bool]) -> Play | None:
    """The book's speakers, if it's a play.

    Only lines that start a paragraph count (`ended(i)`: line i ends its
    paragraph), so a sentence like "კი." that wrapped to a line start isn't
    taken for a name; a name alone on its line always counts. Main speakers start MIN_SPEECHES paragraphs; others
    join them when they look the same (see `_minor`).
    """
    seen: dict[str, _Seen] = {}
    cast: set[str] = set()  # names in the cast list
    for i, line in enumerate(lines):
        text = plain(line.text)
        m = _SPEAKER.match(text)
        # A name alone on its line ("ბერნარდო:") counts even after a full
        # line; one opening a line only when the line before ended.
        alone_here = m is not None and not text[m.end() :].strip()
        if i and not ended(i - 1) and not alone_here:
            continue
        if c := _CAST.match(text):
            cast.add(_name(c.group(1)))
        if m is None or len(m.group(1)) < 2:
            continue  # "ა." and "ბ." number the parts of an exercise
        s = seen.setdefault(_name(m.group(1)), _Seen())
        s.count += 1
        s.bold += line.text.lstrip().startswith(BOLD_ON)
        s.alone += not text[m.end() :].strip()
        s.punct[m.group(2) or "("] += 1
    main = {n for n, s in seen.items() if s.count >= MIN_SPEECHES}
    starts = sum(seen[n].count for n in main)
    if len(main) < 2 or starts < PLAY_SHARE * len(lines):
        return None
    alone = sum(seen[n].alone for n in main)
    own_line = alone >= starts - alone
    punct_seen: Counter[str] = Counter()
    for n in main:
        punct_seen.update({k: v for k, v in seen[n].punct.items() if k != "("})
    punct = punct_seen.most_common(1)[0][0] if punct_seen else "."
    bold = sum(seen[n].bold for n in main) > starts / 2
    minor = {
        n
        for n, s in seen.items()
        if n not in main and _minor(n, s, own_line, punct, bold, n in cast)
    }
    return Play(frozenset(main | minor), frozenset(main), own_line, punct)


def _minor(name: str, s: _Seen, own_line: bool, punct: str, bold: bool, in_cast: bool) -> bool:
    """A speaker with few speeches, set like the main ones.

    At least two speeches (one if the cast list names it, or if it's in bold
    where speakers are bold); a name of at most two words, or "X და Y"
    ("მარცელუს და ბერნარდო") - longer ones are directions like "სტელა
    მხრებს აიჩეჩს."; always followed by the play's punctuation, and where
    speakers stand alone, on a line of its own at least once.
    """
    words = name.split()
    if not (len(words) <= 2 or (len(words) == 3 and words[1] == "და")):
        return False
    if s.count < 2 and not (in_cast or (bold and s.bold)):
        return False
    if own_line:
        return s.alone >= 1 and s.punct[punct] == s.count
    return s.punct[punct] + s.punct["("] == s.count and (not bold or s.bold == s.count)


def _split_at_speakers(lines: list[RawLine], play: Play) -> list[RawLine]:
    """Lines with a speech run into the previous one split off: ") ბლანში. რას"."""
    out: list[RawLine] = []
    for line in lines:
        text = line.text
        cut = next(
            (
                m
                for m in _AFTER_PARENS.finditer(plain(text))
                if _name(m.group(1)) in play.speakers
            ),
            None,
        )
        if cut is None:
            out.append(line)
            continue
        at = _raw_index(text, cut.end())
        out += [replace(line, text=text[:at].rstrip()), replace(line, text=text[at:])]
    return out


def _raw_index(text: str, plain_index: int) -> int:
    """Index in `text` (with style markers) of the plain_index-th visible char."""
    seen = 0
    for i, c in enumerate(text):
        if re.match(f"[{STYLE_CHARS}]", c):
            continue
        if seen == plain_index:
            return i
        seen += 1
    return len(text)


def _drop_prefix(text: str, plain_len: int) -> str:
    """`text` without its first plain_len visible chars, keeping later markers."""
    return text[_raw_index(text, plain_len) :].strip()


def build(
    lines: list[RawLine],
    layout: Layout,
    play: Play,
    dehyphenator: Dehyphenator,
    headings: set[int],
) -> tuple[list[Paragraph], list[Note]]:
    """Paragraphs of a play (lines already filtered and aligned).

    `headings`: indexes of heading lines (by size or as chapter titles).
    """
    heading_ids = {id(lines[i]) for i in headings}
    lines = _split_at_speakers(lines, play)
    paras: list[Paragraph] = []
    speech: list[RawLine] = []  # body lines of the open speech
    speaker = ""  # its speaker, with punctuation, as printed
    started = False  # a speech has come: other paragraphs are directions
    notes: list[Note] = []

    def close_speech() -> None:
        nonlocal speech, speaker
        if not speaker and not speech:
            return
        lines_ = _join_split_verse(speech)
        verse = _is_verse(lines_, layout)
        body = "\n".join(ln.text.strip() for ln in lines_) if verse else _prose(speech)
        head = f"{SPEAKER_ON}{speaker}{SPEAKER_OFF}" if speaker else ""
        if head and body:
            text = head + ("\n" if play.own_line else " ") + body
        else:
            text = head or body
        first = speech[0] if speech else None
        paras.append(
            Paragraph(
                text=text,
                page=opened[0],
                kind=ParagraphKind.SPEECH,
                font_size=first.font_size if first else 0.0,
                y0=opened[1],
            )
        )
        speech, speaker = [], ""

    def _prose(body: list[RawLine]) -> str:
        text = ""
        for ln in body:
            part = ln.text.strip()
            if not text:
                text = part
                continue
            text, found = dehyphenator.join(text, part, ln.page)
            if found:
                notes.append(found)
        return text

    opened = (0, 0.0)  # page and y of the open speech
    in_speech = False

    def open_speech(line: RawLine, who: str) -> None:
        nonlocal speaker, in_speech, opened, started
        close()
        speaker, in_speech, started = who, True, True
        opened = (line.page, line.y0)

    def close() -> None:
        nonlocal in_speech
        if in_speech:
            close_speech()
            in_speech = False

    def add(kind: ParagraphKind, line: RawLine) -> None:
        close()
        paras.append(
            Paragraph(line.text.strip(), line.page, kind, font_size=line.font_size, y0=line.y0)
        )

    def join_last(line: RawLine) -> None:
        paras[-1].text, found = dehyphenator.join(paras[-1].text, line.text.strip(), line.page)
        if found:
            notes.append(found)

    prev: RawLine | None = None
    open_parens = 0  # unclosed "(" in the current block
    for line in lines:
        text = plain(line.text).strip()
        small = layout.small(line)
        new_block = prev is None or new_paragraph(prev, line, layout)

        if id(line) not in heading_ids and new_block and _scene_title(text, line, layout):
            heading_ids.add(id(line))
        if id(line) in heading_ids:
            wrapped = (  # a title on two lines, but not "მაკბეტი" + "მოქმედება პირველი"
                paras
                and paras[-1].kind == ParagraphKind.HEADING
                and not new_block
                and not is_chapter_text(text)
                and not is_chapter_text(paras[-1].text)
            )
            if wrapped:
                join_last(line)
            else:
                add(ParagraphKind.HEADING, line)
            prev, open_parens = line, 0
            continue
        if is_scene_mark(text):
            close()
            if paras and paras[-1].kind != ParagraphKind.SCENE_BREAK:
                paras.append(Paragraph("", line.page, ParagraphKind.SCENE_BREAK, y0=line.y0))
            prev, open_parens = line, 0
            continue

        found = play.speaker(text) if open_parens == 0 else None
        if found and not started and _name(_SPEAKER.match(text).group(1)) not in play.main:  # type: ignore[union-attr]
            found = None  # title and cast lines before the play starts ("თარგმანი.")
        if found and not (found[1] == "" and not play.own_line):
            who, rest = found
            open_speech(line, who)
            if rest:
                speech.append(replace(line, text=_drop_prefix(line.text, len(text) - len(rest))))
            open_parens = rest.count("(") - rest.count(")")
            prev = line
            continue

        # A line that goes on with the speech on the page stays in it, even
        # when set small for a direction inside it ("შუბლი დამიწვეს. (…").
        if in_speech and not new_block and not play.own_line:
            speech.append(line)
            open_parens = max(0, open_parens + text.count("(") - text.count(")"))
            prev = line
            continue
        # Inside a direction that runs on ("(ხმაური" / "საზეიმო ზალაში).").
        continues_parens = open_parens > 0
        direction = text.startswith("(") or (small and not continues_parens)
        if continues_parens:
            if in_speech:
                speech.append(line)
            elif paras:
                join_last(line)
        elif direction:
            if paras and paras[-1].kind == ParagraphKind.STAGE and not new_block and not text.startswith("("):
                join_last(line)
            else:
                add(ParagraphKind.STAGE, line)
        elif in_speech and (play.own_line or not new_block):
            speech.append(line)
        elif started and not play.own_line:
            # A paragraph of its own after the speeches began: a direction.
            if paras and paras[-1].kind == ParagraphKind.STAGE and not new_block:
                join_last(line)
            else:
                add(ParagraphKind.STAGE, line)
        elif started and play.own_line:
            # After a direction, the speaker goes on (no name repeated).
            open_speech(line, "")
            speech.append(line)
        elif paras and paras[-1].kind == ParagraphKind.TEXT and not new_block:
            join_last(line)
        else:
            add(ParagraphKind.TEXT, line)
        open_parens = max(0, open_parens + text.count("(") - text.count(")"))
        prev = line
    close()

    if not play.own_line:
        _spoken_after_directions(paras)
    speeches = sum(p.kind == ParagraphKind.SPEECH for p in paras)
    names = ", ".join(sorted(play.speakers)[:6]) + (" …" if len(play.speakers) > 6 else "")
    notes.append(
        note(
            paras[0].page if paras else 0,
            NoteKind.OTHER,
            "play.detected",
            names,
            speeches=speeches,
            speakers=len(play.speakers),
            style="own" if play.own_line else "inline",
        )
    )
    return [p for p in paras if p.text or p.kind == ParagraphKind.SCENE_BREAK], notes


# Words of someone speaking, not of a stage direction (third person).
_SPOKEN_WORDS = re.compile(
    r"(?<![ა-ჰ])(?:მე|შენ|ჩვენ|თქვენ|მეც|შენც|ჩემი|შენი|ჩვენი|თქვენი|ჩემს|შენს|ჩვენს|თქვენს)(?![ა-ჰ])"
)
_SPOKEN_END = re.compile(r"(?:[?!…]|\.\.)[»“”\")]*$")


def _sounds_spoken(text: str) -> bool:
    """Speech, by its words: a question, exclamation or trailing off, or I/you."""
    return _SPOKEN_END.search(text) is not None or _SPOKEN_WORDS.search(text) is not None


def _spoken_after_directions(paras: list[Paragraph]) -> None:
    """Directions that are really the speaker going on after a direction.

    "ორივენი უხერხულად იცინიან." / "კი, მაგრამ სტელა, მე სად დამაწვენ?":
    the second paragraph has no name, but it speaks. So does one that
    opens with a direction: "(მთელი ხმით) ეეეჰეჰეი! სტელა!". They become
    speeches without a speaker, following the speech before.
    """
    started = False
    for p in paras:
        if p.kind == ParagraphKind.SPEECH:
            started = True
        if not started or p.kind != ParagraphKind.STAGE:
            continue
        text = plain(p.text).strip()
        if text.startswith("("):
            depth, end = 0, len(text)
            for k, c in enumerate(text):
                depth += (c == "(") - (c == ")")
                if depth == 0:
                    end = k + 1
                    break
            rest = text[end:].strip(" .,;:")
            spoken = sum(c.isalpha() for c in rest) >= 2
        else:
            spoken = _sounds_spoken(text)
        if spoken:
            p.kind = ParagraphKind.SPEECH


def new_paragraph(prev: RawLine, line: RawLine, layout: Layout) -> bool:
    """`line` starts a new block, by layout: page top, gap, indent, short line."""
    if line.page != prev.page:
        return layout.paragraph_break(prev, line)
    step = line.y0 - prev.y0
    if layout.paragraph_gap is not None and step >= layout.paragraph_gap - 0.25 * layout.spacing:
        return True
    # A change of type size alone isn't a new block: a speech line set small
    # for the direction in it still goes on with the speech.
    return step > layout.scene_gap or layout.indented(line) or layout.paragraph_break(prev, line)


# A verse line too long for the column goes on at the right, pushed there
# with spaces: "...დანიშნულს" / "                    დროზედ;".
_PUSHED_RIGHT = re.compile(r"^\s{6,}\S")


def _join_split_verse(body: list[RawLine]) -> list[RawLine]:
    """Lines with each split verse line's right-hand part joined to its start."""
    out: list[RawLine] = []
    for ln in body:
        if out and _PUSHED_RIGHT.match(plain(ln.text)):
            out[-1] = replace(out[-1], text=f"{out[-1].text.rstrip()} {ln.text.strip()}", x1=ln.x1)
        else:
            out.append(ln)
    return out


def _scene_title(text: str, line: RawLine, layout: Layout) -> bool:
    """"პირველი სურათი", "მოქმედება მეორე" on a short line of its own."""
    return is_chapter_text(text) and len(text.split()) <= 4 and layout.short(line)


_LINE_END = re.compile(r"[.,;:!?…—–)»“”\"']$")


def _is_verse(body: list[RawLine], layout: Layout) -> bool:
    """Most of the speech's line ends are deliberate.

    A line ends on purpose when the next word would have fit after it, or,
    in ragged text, when it ends at punctuation: verse lines close a phrase,
    wrapped prose stops wherever the margin falls. In justified text a full
    line is always wrapped prose.
    """
    if len(body) < 2:
        return False

    def deliberate(a: RawLine, b: RawLine) -> bool:
        if layout.justified and not layout.short(a):
            return False
        ends = _LINE_END.search(plain(a.text).rstrip()) is not None
        return layout.word_fits(a, b) or (not layout.justified and ends)

    count = sum(deliberate(a, b) for a, b in zip(body, body[1:]))
    return count >= VERSE_SHARE * (len(body) - 1)
