"""Undo line-break hyphenation using word counts from the whole book (milestone 5).

A word split across lines ("არასო-" / "დეს") must be joined, but a real
hyphenated word that happens to break at its hyphen ("ნელ-" / "ნელა") must
keep it. The book itself is the dictionary: words that appear whole inside
lines tell us which form is right.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files

from .messages import note
from .models import STYLE_CHARS, Note, NoteKind, plain

# Letters of the scripts a Georgian book is set in. A split is only joined
# within one script: "XX-" / "ე" (20th) is a number with an ending, not a word.
_SCRIPTS = (
    "ა-ჺჼ-ჿᲐ-ᲺᲽ-Ჿ",  # Georgian: Mkhedruli and Mtavruli capitals
    "A-Za-zÀ-ÖØ-öø-ÿ",  # Latin
    "Ѐ-ӿ",  # Cyrillic
)
LETTER = "".join(_SCRIPTS)
_SCRIPT_RES = [re.compile(f"[{chars}]") for chars in _SCRIPTS]
_WORD = re.compile(rf"[{LETTER}]+(?:-[{LETTER}]+)*")
_TAIL = re.compile(rf"([{LETTER}]+(?:-[{LETTER}]+)*)[-‐]$")  # "... არასო-"
_HEAD = re.compile(rf"[{LETTER}]+(?:-[{LETTER}]+)*")  # "დეს ..."
_LEADING = re.compile(rf"-(?=[{LETTER}])")  # "-რებივით": hyphen moved to next line
_ENDS_IN_LETTER = re.compile(rf"[{LETTER}]$")
SOFT_HYPHEN = "­"
HYPHENS = ("-", SOFT_HYPHEN, "‐")

# Style markers at a line's edges ("<b>არასო-</b>"), set aside while joining.
_TRAILING_STYLE = re.compile(f"[{STYLE_CHARS}]+$")
_LEADING_STYLE = re.compile(f"^[{STYLE_CHARS}]+")



def _script(char: str) -> int:
    return next((n for n, r in enumerate(_SCRIPT_RES) if r.match(char)), -1)


def _fold(word: str) -> str:
    """Words compared regardless of case: Mtavruli "ᲡᲘᲧᲕᲐᲠᲣᲚᲘ" is "სიყვარული"."""
    return word.lower()


@cache
def _word_list() -> tuple[dict[str, tuple[str, ...]], tuple[str, ...]]:
    """compounds.txt: hyphenated compounds (first part -> stems of second
    parts) and stems of words written as one."""
    found: dict[str, list[str]] = defaultdict(list)
    whole: list[str] = []
    text = files(__package__).joinpath("compounds.txt").read_text(encoding="utf-8")
    for line in text.splitlines():
        entry = _fold(line.split("#", 1)[0].strip())
        if "-" in entry:
            first, _, stem = entry.partition("-")
            found[first].append(stem)
        elif entry:
            whole.append(entry)
    return {first: tuple(stems) for first, stems in found.items()}, tuple(whole)


def known_compounds() -> dict[str, tuple[str, ...]]:
    """First part -> stems of second parts of hyphenated compounds."""
    return _word_list()[0]


def known_whole() -> tuple[str, ...]:
    """Stems of words written as one, though they look like repetitions."""
    return _word_list()[1]


# Particles written after a hyphen: "იქნება-მეთქი", "მოვალ-თქო" (quoting).
PARTICLES = ("მეთქი", "თქო")
# Vowels a stem drops when it repeats inflected: "ხტუნვა-ხტუნვით".
_STEM_VOWELS = "აეიოუ"


# Reduplications like "ცალ-ცალკე" need a first part this long; shorter ones
# are usually syllables ("გო-გონა", "ნა-ნახი").
MIN_REDUP = 3
# Both parts this long for a compound known only from its parts being words.
MIN_COMPOUND_PART = 5


def breaks_word(text: str, nxt: str) -> bool:
    """Is there a hyphen at this line break (end of `text` or start of `nxt`)?"""
    return text.endswith(HYPHENS) or (
        _LEADING.match(nxt) is not None and _ENDS_IN_LETTER.search(text) is not None
    )


def _repeats(x: str, y: str) -> bool:
    """A repeated word: "ცალ-ცალკე", or "ხტუნვა-ხტუნვით" (its last vowel dropped)."""
    if len(x) >= MIN_REDUP and y.startswith(x):
        return True
    stem = x[:-1]
    return len(stem) >= MIN_COMPOUND_PART - 1 and x[-1] in _STEM_VOWELS and y.startswith(stem)


@dataclass(slots=True)
class Dehyphenator:
    """Decides each line-break hyphen from words seen whole in the book."""

    counts: Counter[str] = field(default_factory=Counter)
    # first part of an in-line hyphenated word -> its second parts
    # ("ერთ" -> {"ერთი", "ერთმა"}), to recognise unseen forms of compounds
    compounds: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    unseen: list[tuple[int, str]] = field(default_factory=list)  # (page, "x-y")

    @classmethod
    def from_lines(cls, lines: Iterable[str]) -> Dehyphenator:
        """Count words, skipping the fragments next to hyphenated line breaks."""
        self = cls()
        texts = [plain(t).strip() for t in lines if plain(t).strip()]
        for i, text in enumerate(texts):
            words = _WORD.findall(text)
            if i + 1 < len(texts) and breaks_word(text, texts[i + 1]):
                words = words[:-1]
            if i > 0 and breaks_word(texts[i - 1], text):
                words = words[1:]
            self.counts.update(_fold(w) for w in words)
        for word in self.counts:
            first, sep, rest = word.partition("-")
            if sep:
                self.compounds[first].add(rest)
        return self

    def join(self, text: str, nxt: str, page: int) -> tuple[str, Note | None]:
        """Append line `nxt` to paragraph `text`, resolving a hyphen at the break.

        Style markers at the break ("<b>არასო-</b>" / "<b>დეს</b>") are set
        aside, so the hyphen and the letters around it are seen, and put back
        at the join point.
        """
        trail_m, lead_m = _TRAILING_STYLE.search(text), _LEADING_STYLE.match(nxt)
        trail = trail_m.group() if trail_m else ""
        lead = lead_m.group() if lead_m else ""
        left, sep, right, note = self._join(
            text[: len(text) - len(trail)], nxt[len(lead) :], page
        )
        return left + trail + sep + lead + right, note

    def _join(self, text: str, nxt: str, page: int) -> tuple[str, str, str, Note | None]:
        """(text part, separator, next part, note) for a break without edge markers."""
        if text.endswith(SOFT_HYPHEN):  # discretionary hyphen: always join
            return text[:-1], "", nxt, None
        if _LEADING.match(nxt) and _ENDS_IN_LETTER.search(text):
            text, nxt = text + "-", nxt[1:]
        if not text.endswith(HYPHENS):
            return text, " ", nxt, None

        tail, head = _TAIL.search(text), _HEAD.match(nxt)
        if tail is None or head is None:
            # Not letters on both sides ("XX-" / "ე"): keep the hyphen as is.
            return text, "", nxt, None
        x, y = tail.group(1), head.group(0)
        if _script(x[-1]) != _script(y[0]):
            return text, "", nxt, None  # "XX-" / "ე": not one word
        keep, why = self._decide(x, y)
        if keep is None:
            self.unseen.append((page, f"{x}-{y}"))
            keep = False
        found = note(page, NoteKind.HYPHEN, why[0], f"{x}-|{y}", **why[1]) if why else None
        return text[:-1], "-" if keep else "", nxt, found

    def _decide(self, x: str, y: str) -> tuple[bool | None, tuple[str, dict[str, object]] | None]:
        """(keep hyphen?, note message key and values). keep=None: no evidence."""
        x, y = _fold(x), _fold(y)
        hyph, joined = self.counts[f"{x}-{y}"], self.counts[x + y]
        if hyph > joined:
            return True, (
                "hyphen.kept_counts",
                {"hyphenated": f"{x}-{y}", "n_hyphenated": hyph, "joined": x + y, "n_joined": joined},
            )
        if joined:
            return False, None  # clear evidence, nothing to report
        if (whole := known_whole()) and (x + y).startswith(whole):
            return False, ("hyphen.joined_dictionary", {"joined": x + y})
        if y in PARTICLES:
            return True, ("hyphen.kept_particle", {"particle": y})
        if (stems := known_compounds().get(x)) and y.startswith(stems):
            return True, ("hyphen.kept_dictionary", {})
        if _repeats(x, y):
            return True, ("hyphen.kept_redup", {})
        # A compound this first part starts elsewhere, with a second part
        # that begins the same way ("ციხე-კოშკი" for "ციხე-|კოშკისკენ"), or
        # that is a word of its own when both parts are long
        # ("სამხრეთ-|დასავლეთით"). Short parts that are words are usually
        # one word split: "და-|დუმდა", "ახალ-|ზე", "მამა-|კაცზე".
        seconds = self.compounds.get(x, set())
        long_parts = min(len(x), len(y)) >= MIN_COMPOUND_PART
        if seconds and (any(s[:4] == y[:4] for s in seconds) or long_parts and self.counts[y]):
            example = sorted(seconds)[0]
            return True, ("hyphen.kept_compound", {"first": x, "example": f"{x}-{example}"})
        return None, None

    def summary(self) -> Note | None:
        """One note for the splits joined by default (no evidence in the book)."""
        if not self.unseen:
            return None
        examples = ", ".join(w for _, w in self.unseen[:5])
        return note(
            self.unseen[0][0],
            NoteKind.HYPHEN,
            "hyphen.unseen",
            examples + (" …" if len(self.unseen) > 5 else ""),
            n=len(self.unseen),
        )
