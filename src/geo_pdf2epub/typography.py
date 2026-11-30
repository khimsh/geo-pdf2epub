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
from dataclasses import dataclass, field

from .messages import note
from .models import FOOTNOTE_REF, STYLE_CHARS, Footnote, Note, NoteKind, Paragraph, ParagraphKind, plain

_M = f"[{STYLE_CHARS}]*"  # any style markers
LETTER = "ა-ჰA-Za-zА-яЁё"

# (rule, pattern, replacement). Order matters: dashes are made before
# their spacing is fixed.
_RULES: list[tuple[str, re.Pattern[str], str]] = [
    # "_" standing for a dash: between spaces, or opening a paragraph/line.
    ("typo.underscore_dash", re.compile(rf"(?:(?<=\s)|^)_(?=\s)", re.M), "–"),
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
    counts: dict[str, _Count] = field(default_factory=dict)

    def count(self, key: str) -> _Count:
        return self.counts.setdefault(key, _Count())

    def fix(self, text: str, page: int) -> str:
        for key, pattern, repl in _RULES:
            text = self._sub(key, pattern, repl, text, page)
        return _quotes(text, page, self.count("typo.quotes"), self.count("typo.quotes_unsure"))

    def _sub(self, key: str, pattern: re.Pattern[str], repl: str, text: str, page: int) -> str:
        count = self.count(key)

        def one(m: re.Match[str]) -> str:
            new = m.expand(repl)
            s, e = m.span()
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
    for p in paragraphs:
        if p.kind not in _SKIP:
            p.text = fixer.fix(p.text, p.page)
    fixed_notes = [
        Footnote(id=fn.id, label=fn.label, text=fixer.fix(fn.text, fn.page), page=fn.page)
        for fn in footnotes
    ]
    return paragraphs, fixed_notes, fixer.notes()
