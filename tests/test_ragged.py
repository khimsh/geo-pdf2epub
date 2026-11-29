"""Ragged-right text without paragraph indents, as amateur Word files have.

Every line stops short somewhere, so a short line says nothing; what tells
a paragraph's last line is that the next word would have fit after it.
Pages here are wrapped like a word processor does: greedily, at a fixed
width, 6pt per letter.
"""

from __future__ import annotations

import random

from geo_pdf2epub.models import RawLine
from geo_pdf2epub.paragraphs import Layout, build_paragraphs

WORDS = (
    "ალისა წყლის პირას დასთან ერთად უსაქმოდ იჯდა და ფიქრობდა რომ წიგნში არც "
    "სურათები იყო არც დიალოგი მზე აჭერდა ბალახი შრიალებდა ბოცვერი მორბოდა "
    "საათს დახედა გაიქცა მინდორზე ღრმა სოროში ჩაძვრა გაკვირვებული ხედავდა "
    "როგორ ეცემოდა ნელა ნელა ქვემოთ თაროებზე ქილები იდგა მურაბით სავსე"
).split()
LETTER, WIDTH, LEFT, STEP, PER_PAGE = 6.0, 60, 36.0, 16.0, 30


def paragraphs(n: int, seed: int = 1) -> list[str]:
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        words = [rnd.choice(WORDS) for _ in range(rnd.randint(8, 45))]
        out.append(" ".join(words) + rnd.choice(".!?…"))
    return out


def wrap(text: str) -> list[str]:
    rows, cur = [], ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > WIDTH:
            rows.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    return [*rows, cur]


def book(paras: list[str], paragraph_space: float = 0.0, scene_after: int = -1) -> list[RawLine]:
    lines: list[RawLine] = []
    page, y = 0, 40.0
    for n, para in enumerate(paras):
        for row in wrap(para):
            if y > 40 + STEP * PER_PAGE:
                page, y = page + 1, 40.0
            lines.append(RawLine(page=page, text=row, x0=LEFT, y0=y, x1=LEFT + LETTER * len(row),
                                 y1=y + 11, font_size=11.0, font="f"))
            y += STEP
        y += paragraph_space + (2.5 * STEP if n == scene_after else 0)
    return lines


def texts(lines: list[RawLine]) -> list[str]:
    paras, _ = build_paragraphs(lines)
    return [p.text if p.kind.value == "text" else f"[{p.kind.value}]" for p in paras]


def test_ragged_text_is_told_from_justified() -> None:
    layout = Layout.of(book(paragraphs(40)))
    assert not layout.justified
    assert layout.paragraph_gap is None


def readable(paras: list[str]) -> list[str]:
    """`paras` as they can be told apart on the page: a paragraph whose last
    line has no room for the next word (and a letter to spare, for the
    width estimate) shows no break, so it runs into the next one."""
    out: list[str] = []
    joined = False
    for para in paras:
        if joined:
            out[-1] += " " + para
        else:
            out.append(para)
        nxt = paras[paras.index(para) + 1].split()[0] if para is not paras[-1] else ""
        joined = bool(nxt) and len(wrap(para)[-1]) + 1 + len(nxt) + 1 > WIDTH
    return out


def test_ragged_paragraphs_without_indents_are_rebuilt() -> None:
    paras = paragraphs(40)
    expected = readable(paras)
    assert 30 < len(expected) < 40  # a few breaks can't be seen at all
    assert texts(book(paras)) == expected
    _, notes = build_paragraphs(book(paras))
    assert any("ragged-right" in n.context for n in notes)


def test_space_between_paragraphs_is_a_paragraph_break_not_a_scene_break() -> None:
    paras = paragraphs(40, seed=2)
    lines = book(paras, paragraph_space=0.6 * STEP)
    assert Layout.of(lines).paragraph_gap is not None
    assert texts(lines) == paras


def test_larger_gap_in_spaced_text_is_still_a_scene_break() -> None:
    paras = paragraphs(40, seed=3)
    out = texts(book(paras, paragraph_space=0.6 * STEP, scene_after=9))
    assert out == [*paras[:10], "[scene_break]", *paras[10:]]
