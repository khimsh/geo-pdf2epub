"""Fix typing leftovers in punctuation: dashes, quotes and spaces.

Digitized books carry the habits of whoever typed them: "_" for a dash,
straight quotes ("...") for Georgian „...“, a figure dash (‒) that many
e-reader fonts lack, a dash glued to a word, double spaces. Each rule
here fixes only what is clearly such a leftover; a quote mark that could
open or close is left as it is and counted. Every rule makes one note
with its count and a few examples, so the report shows what changed.

Text carries style markers (models.py); they're seen through where a
rule looks at the letters around a mark.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .hyphens import PARTICLES, known_compounds
from .messages import note
from .models import BOLD_OFF, BOLD_ON, FOOTNOTE_REF, STYLE_CHARS, Footnote, Note, NoteKind, Paragraph, ParagraphKind, plain

_M = f"[{STYLE_CHARS}]*"  # any style markers
LETTER = "ა-ჰA-Za-zА-яЁё"

# Bold that stops at a word's hyphen, or takes in the bracket after the word.
_BOLD_EDGES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"(?<=[ა-ჰ]){BOLD_OFF}-{BOLD_ON}(?=[ა-ჰ])"), "-"),
    (re.compile(rf"(?<=[ა-ჰ])-{BOLD_OFF}([ა-ჰ])(?![ა-ჰ])"), rf"-\1{BOLD_OFF}"),
    (re.compile(rf"{BOLD_ON}\({BOLD_OFF}"), "("),
    (re.compile(rf"(\s*\(){BOLD_OFF}"), rf"{BOLD_OFF}\1"),
]

# (rule, pattern, replacement). Order matters: dashes are made before
# their spacing is fixed.
_RULES: list[tuple[str, re.Pattern[str], str]] = [
    # "_" standing for a dash (old Georgian fonts draw it as one). Before a
    # number it's a minus: "[_4; 5]"; between numbers a range: "(1)_(4)".
    ("typo.underscore_minus", re.compile(rf"(?<=[\s(\[{{;:,])({_M})_(?=\d)"), r"\1−"),
    ("typo.underscore_dash", re.compile(r"(?<=[\d)])_(?=[\d(])"), "–"),
    ("typo.underscore_dash", re.compile(r"(?<=\))_(?=[ა-ჰ]{1,3}(?![ა-ჰ]))"), "-"),  # "(2)_ზე"
    ("typo.underscore_dash", re.compile(r"(?<=[“„\"«])_(?=[“”\"»])"), "–"),
    # Between spaces, opening a line, or run into the words: "კი_A".
    ("typo.underscore_dash", re.compile(r"(?:(?<=\s)|^)_(?=\s|$)", re.M), "–"),
    ("typo.underscore_dash", re.compile(rf"((?:(?<=\s)|^){_M})_(?=[{LETTER}„«])", re.M), r"\1– "),
    ("typo.underscore_dash", re.compile(rf"([^\s_]{_M})_(?=\s|$)", re.M), r"\1 –"),
    ("typo.underscore_dash", re.compile(rf"([ა-ჰ]{_M})_(?=[^\s_])"), r"\1 – "),
    ("typo.underscore_dash", re.compile(rf"([^\s_]{_M})_(?={_M}[ა-ჰ])"), r"\1 – "),
    # U+2012 FIGURE DASH used for dialogue: the en dash is the one fonts have.
    ("typo.figure_dash", re.compile("‒"), "–"),
    # A hyphen between spaces is a dash: "ფრანგულად: - Ou est".
    ("typo.hyphen_dash", re.compile(r"(?:(?<=\s)|^)-(?=\s)", re.M), "–"),
    # A dash glued to the next word: "–ეს" -> "– ეს".
    ("typo.dash_space", re.compile(rf"(?:(?<=\s)|^)({_M})–(?={_M}[{LETTER}„«])", re.M), r"\1– "),
    # A dash glued to the word before it: "მეფისამ,–" -> "მეფისამ, –".
    ("typo.dash_space", re.compile(rf"([{LETTER},.!?;:…»“]{_M})–(?=\s|$)", re.M), r"\1 –"),
    # Two or more spaces between words (justified lines, careless typing).
    ("typo.spaces", re.compile(r"(?<=\S) {2,}(?=\S)"), " "),
    # A space before punctuation after a word: "როზენკრანც ?" -> "როზენკრანც?".
    # Not before an ellipsis, which may open a phrase (" ...თურმე").
    ("typo.space_punct", re.compile(rf"([{LETTER}]{_M}) +(?=[,;:!?]|\.(?!\.))"), r"\1"),
]

# An address or a file name keeps its "_".
_ADDRESS = re.compile(r"[A-Za-z]{2}|//|@")
# A word with a hyphen left in its middle: "ჩანაწე-რი".
_SPLIT = re.compile(r"(?<![\w-])([ა-ჰ]{2,})-([ა-ჰ]{2,})(?![\w-])")
_UNDERSCORED = re.compile(r"(?<![\w-])([ა-ჰ]+)_([ა-ჰ]+)(?![\w-])")
_WORD = re.compile(r"(?<![\w-])[ა-ჰ]+(?:-[ა-ჰ]+)*(?![\w-])")
# The book writes the word whole at least this many times.
MIN_WHOLE = 3
# A dash typed for the hyphen of a split word, at a line's end or left inside
# one: "თვა– ლისმომჭრელი". A real dash can be glued to its word just so.
_DASH_SPLIT = re.compile(
    rf"(?<![\w-])([ა-ჰ]{{2,}})({_M})[–—‒]({_M}) +({_M})([ა-ჰ]{{2,}})(?![\w-])"
)
# A book with this many proven splits of the kind has the habit.
MIN_DASH_SPLITS = 3

_STYLE = re.compile(f"[{STYLE_CHARS}]")
# Before an opening quote: start, space, bracket or dash.
_OPENS_AFTER = set(" \n\t([{–—-«„")


@dataclass(slots=True)
class _Count:
    n: int = 0
    page: int = 0
    examples: list[str] = field(default_factory=list)

    def add(self, page: int, before: str, after: str) -> None:
        if not self.n:
            self.page = page
        self.n += 1
        if len(self.examples) < 3:
            self.examples.append(f"{before} → {after}")


def _snippet(text: str, start: int, end: int) -> str:
    """The words around a change, for the report."""
    left = text.rfind(" ", 0, max(0, start - 8))
    right = text.find(" ", end + 8)
    words = plain(FOOTNOTE_REF.sub("", text[left + 1 : right if right != -1 else len(text)]))
    return words.strip().replace("\n", " / ")  # verse lines


def _neighbour(text: str, i: int, step: int) -> str:
    """The first character from `i` in direction `step` that isn't a style marker."""
    while 0 <= i < len(text) and _STYLE.match(text[i]):
        i += step
    return text[i] if 0 <= i < len(text) else ""


def _quotes(text: str, page: int, fixed: _Count, unsure: _Count) -> str:
    """Straight double quotes to Georgian „…“, decided by what's around each one."""
    if '"' not in text:
        return text
    chars = list(text)
    changed: list[int] = []
    for i, c in enumerate(text):
        if c != '"':
            continue
        before, after = _neighbour(text, i - 1, -1), _neighbour(text, i + 1, 1)
        opens = (before == "" or before in _OPENS_AFTER) and after not in ("", " ", "\n")
        closes = before not in ("", " ", "\n") and (after == "" or not after.isalnum())
        if opens == closes:  # alone between spaces, or inside a word
            unsure.add(page, _snippet(text, i, i + 1), "?")
            continue
        chars[i] = "„" if opens else "“"
        changed.append(i)
    new = "".join(chars)
    for i in changed:
        fixed.add(page, _snippet(text, i, i + 1), _snippet(new, i, i + 1))
    return new


@dataclass(slots=True)
class _Fixer:
    words: Counter[str] = field(default_factory=Counter)  # the book's
    counts: dict[str, _Count] = field(default_factory=dict)
    dash_splits: set[tuple[str, str]] = field(default_factory=set)  # for `_dash_split`

    def learn(self, texts: list[str]) -> None:
        """Count the book's words, and find the dashes that split one.

        The first part must be no word of its own anywhere else. The joined
        word, seen elsewhere, proves the split; in a book that has several
        proven ones the first part is enough.
        """
        texts = [plain(t) for t in texts]
        for text in texts:
            self.words.update(_WORD.findall(text))
        pairs = [(m[1], m[5]) for text in texts for m in _DASH_SPLIT.finditer(text)]
        glued = Counter(x for x, _ in pairs)
        broken = [(x, y) for x, y in pairs if self.words[x] <= glued[x] and y not in PARTICLES]
        proven = [(x, y) for x, y in broken if self.words[x + y]]
        self.dash_splits = set(broken if len(proven) >= MIN_DASH_SPLITS else proven)

    def count(self, key: str) -> _Count:
        return self.counts.setdefault(key, _Count())

    def fix(self, text: str, page: int) -> str:
        for pattern, repl in _BOLD_EDGES:
            text = pattern.sub(repl, text)
        text = self._compounds(text, page)
        text = self._dash_split(text, page)
        for key, pattern, repl in _RULES:
            text = self._sub(key, pattern, repl, text, page)
        text = self._whole(text, page)
        return _quotes(text, page, self.count("typo.quotes"), self.count("typo.quotes_unsure"))

    def _compounds(self, text: str, page: int) -> str:
        """With "-" for a "_" in a word written with a hyphen elsewhere: "ძალ_ღონით"."""
        def one(m: re.Match[str]) -> str:
            word = f"{m[1]}-{m[2]}"
            stems = known_compounds().get(m[1], ())
            if not self.words[word] and not (stems and m[2].startswith(stems)):
                return m[0]
            self.count("typo.underscore_dash").add(page, m[0], word)
            return word

        return _UNDERSCORED.sub(one, text)

    def _dash_split(self, text: str, page: int) -> str:
        """With words split by a dash joined: "თვა– ლისმომჭრელი"; and with a
        hyphen for the dash before a particle: "დაბრუნდი– მეთქი"."""
        def one(m: re.Match[str]) -> str:
            x, y = m[1], m[5]
            if y not in PARTICLES and (x, y) not in self.dash_splits:
                return m[0]
            hyphen = "-" if y in PARTICLES else ""
            self.count("typo.dash_split").add(page, plain(m[0]), f"{x}{hyphen}{y}")
            return f"{x}{m[2]}{hyphen}{m[3]}{m[4]}{y}"

        return _DASH_SPLIT.sub(one, text)

    def _whole(self, text: str, page: int) -> str:
        """Without a hyphen left inside a word: it's seen so only once, whole
        several times, and its parts aren't words, as those of "ციხე-კოშკი"
        are, nor alike, as those of "ალთა-ბალთა"."""
        count = self.count("typo.split_word")

        def one(m: re.Match[str]) -> str:
            x, y = m.groups()
            if (
                self.words[m[0]] > 1 or self.words[x + y] < MIN_WHOLE or self.words[x] or self.words[y]
                or x[-2:] == y[-2:] or x[-3:] in y or y in PARTICLES or x in known_compounds()
            ):
                return m[0]
            count.add(page, m[0], x + y)
            return x + y

        return _SPLIT.sub(one, text)

    def _sub(self, key: str, pattern: re.Pattern[str], repl: str, text: str, page: int) -> str:
        count = self.count(key)

        def one(m: re.Match[str]) -> str:
            new = m.expand(repl)
            s, e = m.span()
            if key.startswith("typo.underscore"):
                left, right = m.string[:s].split(" ")[-1], m.string[e:].split(" ")[0]
                if _ADDRESS.search(plain(left)) or _ADDRESS.search(plain(right)):
                    return m[0]
            after = m.string[:s] + new + m.string[e:]
            count.add(page, _snippet(m.string, s, e), _snippet(after, s, s + len(new)))
            return new

        return pattern.sub(one, text)

    def notes(self) -> list[Note]:
        return [
            note(c.page, NoteKind.TYPOGRAPHY, key, "; ".join(c.examples), n=c.n)
            for key, c in self.counts.items()
            if c.n
        ]


# Paragraphs whose text is not prose: a picture's file name.
_SKIP = (ParagraphKind.IMAGE, ParagraphKind.SCENE_BREAK)


def fix(
    paragraphs: list[Paragraph], footnotes: list[Footnote]
) -> tuple[list[Paragraph], list[Footnote], list[Note]]:
    """Paragraphs and footnotes with typing leftovers fixed, and a note per rule."""
    fixer = _Fixer()
    fixer.learn([p.text for p in paragraphs if p.kind not in _SKIP] + [fn.text for fn in footnotes])
    for p in paragraphs:
        if p.kind not in _SKIP:
            p.text = fixer.fix(p.text, p.page)
    fixed_notes = [
        Footnote(id=fn.id, label=fn.label, text=fixer.fix(fn.text, fn.page), page=fn.page)
        for fn in footnotes
    ]
    return paragraphs, fixed_notes, fixer.notes()
