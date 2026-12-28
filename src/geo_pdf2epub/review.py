"""The review page: each uncertain decision with the PDF lines and the EPUB text.

The text report says what was decided; this page shows it. Each note
becomes a card: the decision, a strip of the PDF page with the spot
highlighted, and the converted text around it, so a person checking the
book compares them at a glance instead of opening the PDF at that page.

Two steps, so this module stays free of PyMuPDF: `looks` says where to
look on each note's page, extract.review_crops renders those spots, and
`render` writes the page (one self-contained HTML file).
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, fields
from html import escape

from .messages import CONTEXTS, KIND_NAMES, PAGE, Lang, context, decision
from .metadata import Metadata
from .models import Chapter, Crop, Look, Note, NoteKind, ParagraphKind, plain

# Words of an anchor searched on the page: few enough to stay on one line.
ANCHOR_WORDS = 4
# Characters of EPUB text shown on each side of the spot.
EXCERPT = 160

_HYPHEN_SPLIT = re.compile(r"(\S+?)-\|(\S+)")  # "ერთ-|ერთი"
_FIRST_SPLIT = re.compile(r"([^\s,]+?)-([^\s,]+)")  # "წამოწ-ვეთ, მო-სახდენიც, …"


def ordered(notes: list[Note]) -> list[Note]:
    """Notes in the order the page shows them: by page, then kind."""
    return sorted(notes, key=lambda n: (n.page, n.kind))


@dataclass(frozen=True, slots=True)
class _Spot:
    """What a note is about: where to look in the PDF, what to find in the EPUB."""

    look: Look | None
    epub: str = ""  # text to find in the converted book
    removed: bool = False  # the note is about text left out of the EPUB


# Notes about what was left out of the EPUB on purpose.
_REMOVED = {
    "clean.edge",
    "clean.page_numbers",
    "clean.tab",
    "titlepage.replaced",
    "image.small",
    "image.repeated",
    "image.background",
}
# Notes about the book as a whole, or a heading that became a chapter
# title (not a paragraph): no one spot in the EPUB text to show.
_NO_EPUB_SPOT = {
    "chapters.none",
    "chapter.by_size",
    "heading.in_opening",
    "contents.not_found",
    "heading.no_words",
    "bookmark.not_found",
    "bookmarks",
    "contents",
    "dictionary",
    "chapter.too_many",
    "play.detected",
    "footnote.linked",
    "legacy.fonts",
    "legacy.unknown",
    "para.ragged",
}


# Notes about the whole book: no one page to show, the decision says it all.
_BOOK_WIDE = {
    "text.font_table",
    "bookmarks",
    "contents",
    "dictionary",
    "chapter.too_many",
    "footnote.linked",
    "chapters.none",
    "para.ragged",
    "play.detected",
    "legacy.fonts",
    "legacy.unknown",
    "clean.page_numbers",
    "clean.tab",
}


def _first_words(text: str, n: int = ANCHOR_WORDS) -> str:
    return " ".join(text.split()[:n])


def _spot(n: Note) -> _Spot:
    spot = _find(n)
    if n.key in _BOOK_WIDE:
        return _Spot(None)
    if n.key in _REMOVED:
        return _Spot(spot.look, removed=True)
    if n.key in _NO_EPUB_SPOT or n.kind == NoteKind.METADATA:
        return _Spot(spot.look)
    return spot


def _find(n: Note) -> _Spot:
    params = dict(n.params)
    if n.key in CONTEXTS:  # generated text ("3 picture(s)"): show the page
        return _Spot(Look(n.page, ""))
    if n.key.startswith("hyphen.kept"):
        m = _HYPHEN_SPLIT.fullmatch(n.context)
        if m:
            x, y = m.groups()
            return _Spot(Look(n.page, f"{x}-", near=y, below=True), epub=f"{x}-{y}")
    if n.key == "hyphen.unseen":
        m = _FIRST_SPLIT.match(n.context)
        if m:
            x, y = m.groups()
            return _Spot(Look(n.page, f"{x}-", near=y, below=True), epub=x + y)
    if n.key.startswith("typo."):
        before, _, after = n.context.split("; ")[0].partition(" → ")
        line = before.split(" / ")[0]  # verse: first line only
        return _Spot(Look(n.page, line), epub=after.split(" / ")[0] if after != "?" else line)
    if n.kind == NoteKind.METADATA:
        line = str(params.get("line") or n.context)
        return _Spot(Look(n.page, _first_words(line)))
    if n.kind == NoteKind.IMAGE or n.key in ("text.unmapped", "legacy.fonts", "spacing.joined"):
        # A picture, damaged text or spaced letters: the search can't
        # find these, the whole page shows them.
        return _Spot(Look(n.page, ""), epub=_first_words(n.context) if n.kind != NoteKind.IMAGE else "")
    words = _first_words(n.context)
    return _Spot(Look(n.page, words), epub=words)


def looks(notes: list[Note]) -> list[Look | None]:
    """Where to look in the PDF for each note, in `ordered` order."""
    return [_spot(n).look for n in ordered(notes)]


# --- the page ---------------------------------------------------------------

_TEXT: dict[Lang, dict[str, str]] = {
    "en": {
        "title": "Decisions to check",
        "intro": "Each card is a decision the converter wasn't sure about: the PDF on "
        "the left, the EPUB text on the right. Tick a card once you've checked it; "
        "the ticks are kept in this browser.",
        "all": "All",
        "pdf": "PDF",
        "epub": "EPUB",
        "whole": "not found on the page: the whole page is shown",
        "no_text": "not found in the EPUB text",
        "removed": "left out of the EPUB",
        "checked": "checked",
        "hide_checked": "hide checked",
        "metadata": "Book details",
        "none": "No uncertain decisions.",
        "no_pdf": "no PDF (converted from JSON)",
    },
    "ka": {
        "title": "გადასამოწმებელი გადაწყვეტილებები",
        "intro": "ყოველი ბარათი ერთი გადაწყვეტილებაა, რომელშიც პროგრამა დარწმუნებული "
        "არ იყო: მარცხნივ PDF-ია, მარჯვნივ EPUB-ის ტექსტი. გადამოწმებულ ბარათს "
        "მონიშვნა დაუსვით; მონიშვნები ამ ბრაუზერში შეინახება.",
        "all": "ყველა",
        "pdf": "PDF",
        "epub": "EPUB",
        "whole": "გვერდზე ვერ მოიძებნა: ნაჩვენებია მთელი გვერდი",
        "no_text": "EPUB-ის ტექსტში ვერ მოიძებნა",
        "removed": "EPUB-ში არ შევიდა",
        "checked": "გადამოწმებულია",
        "hide_checked": "გადამოწმებულების დამალვა",
        "metadata": "წიგნის მონაცემები",
        "none": "გადასამოწმებელი გადაწყვეტილებები არ არის.",
        "no_pdf": "PDF არ არის (JSON-იდან გადაყვანილი)",
    },
}

_FIELD_NAMES: dict[Lang, dict[str, str]] = {
    "en": {
        "title": "Title",
        "author": "Author",
        "translator": "Translator",
        "illustrator": "Illustrator",
        "digitizer": "Digital edition",
        "publisher": "Publisher",
        "date": "Date",
        "isbn": "ISBN",
        "description": "Description",
    },
    "ka": {
        "title": "სათაური",
        "author": "ავტორი",
        "translator": "მთარგმნელი",
        "illustrator": "ილუსტრატორი",
        "digitizer": "ციფრული ვერსია",
        "publisher": "გამომცემელი",
        "date": "თარიღი",
        "isbn": "ISBN",
        "description": "აღწერა",
    },
}


def _texts(chapters: list[Chapter]) -> list[tuple[int, str]]:
    """(page, plain text) of every paragraph and footnote, in book order."""
    out: list[tuple[int, str]] = []
    for ch in chapters:
        out += [
            (p.page, plain(p.text))
            for p in ch.paragraphs
            if p.kind not in (ParagraphKind.IMAGE, ParagraphKind.SCENE_BREAK)
        ]
        out += [(fn.page, plain(fn.text)) for fn in ch.footnotes]
    return out


def _excerpt(texts: list[tuple[int, str]], page: int, key: str) -> str | None:
    """The EPUB text around `key`, marked, from a paragraph near `page`."""
    if not key.strip():
        return None
    # A paragraph starts at or a few pages before the page it's on.
    near = sorted((t for t in texts if page - 3 <= t[0] <= page), key=lambda t: -t[0])
    for _, text in near:
        i = text.find(key)
        if i != -1:
            start, end = max(0, i - EXCERPT), min(len(text), i + len(key) + EXCERPT)
            return (
                ("…" if start else "")
                + escape(text[start:i])
                + f"<mark>{escape(key)}</mark>"
                + escape(text[i + len(key) : end])
                + ("…" if end < len(text) else "")
            ).replace("\n", "<br>")
    return None


def _crop_html(crop: Crop | None, t: dict[str, str]) -> str:
    if crop is None:
        return f'<p class="missing">{escape(t["no_pdf"])}</p>'
    data = base64.b64encode(crop.jpeg).decode()
    boxes = "".join(
        f'<span class="hl" style="left:{100 * x0:.2f}%;top:{100 * y0:.2f}%;'
        f'width:{100 * (x1 - x0):.2f}%;height:{100 * (y1 - y0):.2f}%"></span>'
        for x0, y0, x1, y1 in crop.boxes
    )
    whole = f'<p class="missing">{escape(t["whole"])}</p>' if crop.missed else ""
    cls = "shot" if crop.boxes else "shot whole"
    return (
        f'<div class="{cls}"><img src="data:image/jpeg;base64,{data}" alt="">{boxes}</div>{whole}'
    )


def render(
    notes: list[Note],
    crops: list[Crop | None],
    chapters: list[Chapter],
    meta: Metadata,
    lang: Lang = "ka",
) -> str:
    """The review page as one HTML file. `crops` match `ordered(notes)`."""
    t = _TEXT[lang]
    kinds = KIND_NAMES[lang]
    rows = ordered(notes)
    texts = _texts(chapters)

    counts: dict[NoteKind, int] = {}
    for n in rows:
        counts[n.kind] = counts.get(n.kind, 0) + 1
    chips = [f'<button class="chip on" data-kind="">{escape(t["all"])} <b>{len(rows)}</b></button>']
    chips += [
        f'<button class="chip" data-kind="{k.value}">{escape(kinds[k])} <b>{c}</b></button>'
        for k, c in counts.items()
    ]

    details = "".join(
        f"<dt>{escape(_FIELD_NAMES[lang][f.name])}</dt><dd>{escape(str(value))}</dd>"
        for f in fields(meta)
        if f.name in _FIELD_NAMES[lang] and (value := getattr(meta, f.name))
    )

    cards = []
    for n, crop in zip(rows, crops):
        # Stable across re-conversions, so ticks stay on the same decisions.
        card_id = escape(f"{n.page}|{n.key}|{n.context}", quote=True)
        spot = _spot(n)
        found = _excerpt(texts, n.page, spot.epub)
        if spot.removed:
            epub = f'<p class="missing">{escape(t["removed"])}</p>'
        elif found is None and spot.epub:
            epub = f'<p class="missing">{escape(t["no_text"])}</p>'
        else:
            epub = f'<p class="text">{found}</p>' if found else ""
        pdf_side = (
            f'<figure><figcaption>{escape(t["pdf"])}</figcaption>{_crop_html(crop, t)}</figure>'
            if spot.look is not None
            else ""
        )
        epub_side = (
            f'<figure><figcaption>{escape(t["epub"])}</figcaption>{epub}</figure>' if epub else ""
        )
        cards.append(
            f'<article class="card" data-kind="{n.kind.value}" data-id="{card_id}">'
            f'<header><span class="page">{escape(PAGE[lang])}{n.page + 1}</span>'
            f'<span class="kind">{escape(kinds[n.kind])}</span>'
            f'<label class="tick"><input type="checkbox"> {escape(t["checked"])}</label></header>'
            f'<p class="decision">{escape(decision(n, lang))}</p>'
            f'<p class="context">{escape(context(n, lang))}</p>'
            # One column when there's no EPUB text to show beside the PDF.
            + (
                f'<div class="sides{"" if pdf_side and epub_side else " one"}">'
                f"{pdf_side}{epub_side}</div>"
                if pdf_side or epub_side
                else ""
            )
            + "</article>"
        )

    title = meta.title or ""
    body = "\n".join(cards) if cards else f'<p class="none">{escape(t["none"])}</p>'
    return _PAGE.format(
        lang=lang,
        title=escape(title),
        heading=escape(t["title"]),
        author=escape(meta.author or ""),
        intro=escape(t["intro"]),
        details_title=escape(t["metadata"]),
        details=details,
        chips="".join(chips),
        hide_checked=escape(t["hide_checked"]),
        cards=body,
        # A JS string inside <script>: HTML escaping doesn't apply there.
        key=json.dumps(f"geo-pdf2epub:{meta.identifier()}").replace("<", "\\u003c"),
    )


_PAGE = """<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · {heading}</title>
<style>
:root {{
  --bg: #f6f5f1; --card: #ffffff; --ink: #1d1d1b; --muted: #6b6a66;
  --line: #e2e0d8; --accent: #2f5d8a; --mark: #ffe58a; --hl: rgba(255, 196, 0, .38);
  --hl-edge: #d79b00; --done: #eef3ea;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #161615; --card: #20201e; --ink: #ecebe6; --muted: #9c9a93;
    --line: #34332f; --accent: #8db7e0; --mark: #6b5a12; --hl: rgba(255, 196, 0, .32);
    --hl-edge: #f0b400; --done: #1e2a1d;
  }}
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--ink);
  font: 16px/1.55 "Noto Sans Georgian", "BPG Arial", system-ui, sans-serif; }}
main {{ max-width: 1180px; margin: 0 auto; padding: 24px 16px 64px; }}
h1 {{ font-size: 1.5rem; margin: 0 0 .2rem; }}
.sub {{ color: var(--muted); margin: 0 0 1rem; }}
.intro {{ max-width: 70ch; color: var(--muted); }}
dl {{ display: grid; grid-template-columns: max-content 1fr; gap: .2rem 1rem;
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: .8rem 1rem; margin: 1rem 0; }}
dt {{ color: var(--muted); }} dd {{ margin: 0; }}
h2 {{ font-size: 1rem; margin: 1.5rem 0 .4rem; }}
.bar {{ position: sticky; top: 0; z-index: 2; background: var(--bg);
  padding: .6rem 0; display: flex; flex-wrap: wrap; gap: .4rem; align-items: center;
  border-bottom: 1px solid var(--line); margin-bottom: 1rem; }}
.chip {{ font: inherit; font-size: .9rem; border: 1px solid var(--line); background: var(--card);
  color: var(--ink); border-radius: 999px; padding: .25rem .75rem; cursor: pointer; }}
.chip b {{ color: var(--muted); font-weight: 600; }}
.chip.on {{ background: var(--accent); border-color: var(--accent); color: var(--bg); }}
.chip.on b {{ color: inherit; }}
.hide {{ margin-left: auto; font-size: .9rem; color: var(--muted); }}
.card {{ background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  padding: 1rem; margin: 0 0 1rem; }}
.card.done {{ background: var(--done); }}
.card header {{ display: flex; gap: .6rem; align-items: center; font-size: .9rem; }}
.page {{ font-weight: 700; }}
.kind {{ color: var(--muted); }}
.tick {{ margin-left: auto; color: var(--muted); cursor: pointer; }}
.decision {{ margin: .4rem 0 .2rem; font-weight: 600; }}
.context {{ margin: 0 0 .8rem; color: var(--muted); font-size: .9rem; overflow-wrap: anywhere; }}
.sides {{ display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; }}
.sides.one {{ grid-template-columns: minmax(0, 560px); }}
figure {{ margin: 0; min-width: 0; }}
figcaption {{ font-size: .75rem; letter-spacing: .06em; text-transform: uppercase;
  color: var(--muted); margin-bottom: .3rem; }}
.shot {{ position: relative; border: 1px solid var(--line); border-radius: 6px;
  overflow: hidden; background: #fff; }}
.shot img {{ display: block; width: 100%; height: auto; }}
.shot.whole {{ max-width: 360px; }}
.hl {{ position: absolute; background: var(--hl); outline: 2px solid var(--hl-edge);
  border-radius: 2px; }}
.text {{ margin: 0; padding: .7rem .9rem; border: 1px solid var(--line); border-radius: 6px;
  font-family: "Noto Serif Georgian", "BPG Nino Mtavruli", Georgia, serif; }}
mark {{ background: var(--mark); color: inherit; padding: 0 .1em; border-radius: 2px; }}
.missing {{ color: var(--muted); font-size: .85rem; font-style: italic; margin: .3rem 0 0; }}
.none {{ color: var(--muted); }}
@media (max-width: 760px) {{ .sides {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<main>
<h1>{heading}</h1>
<p class="sub">{author} — {title}</p>
<p class="intro">{intro}</p>
<h2>{details_title}</h2>
<dl>{details}</dl>
<div class="bar">{chips}
<label class="hide"><input type="checkbox" id="hide"> {hide_checked}</label></div>
{cards}
</main>
<script>
(() => {{
  const KEY = {key};
  let done = {{}};
  try {{ done = JSON.parse(localStorage.getItem(KEY) || "{{}}"); }} catch (e) {{}}
  const save = () => {{ try {{ localStorage.setItem(KEY, JSON.stringify(done)); }} catch (e) {{}} }};
  const cards = [...document.querySelectorAll(".card")];
  let kind = "";
  const hide = document.getElementById("hide");
  const show = () => cards.forEach(c => {{
    const ok = (!kind || c.dataset.kind === kind) && !(hide.checked && done[c.dataset.id]);
    c.style.display = ok ? "" : "none";
  }});
  cards.forEach(c => {{
    const box = c.querySelector(".tick input");
    box.checked = !!done[c.dataset.id];
    c.classList.toggle("done", box.checked);
    box.addEventListener("change", () => {{
      if (box.checked) done[c.dataset.id] = 1; else delete done[c.dataset.id];
      c.classList.toggle("done", box.checked);
      save(); show();
    }});
  }});
  document.querySelectorAll(".chip").forEach(b => b.addEventListener("click", () => {{
    document.querySelectorAll(".chip").forEach(x => x.classList.toggle("on", x === b));
    kind = b.dataset.kind; show();
  }}));
  hide.addEventListener("change", show);
}})();
</script>
</body>
</html>
"""
