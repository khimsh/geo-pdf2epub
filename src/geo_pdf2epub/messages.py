"""Report messages in English and Georgian.

Stages make notes with `note(...)`: a message key and its values. The
note keeps the English text as `decision` (what tests and the sample check
read), and report.py writes the report in either language from the key.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .models import Note, NoteKind

Lang = str  # "en" or "ka"
Template = str | Callable[[dict[str, Any]], str]

LANGS = ("ka", "en")

KIND_NAMES: dict[Lang, dict[NoteKind, str]] = {
    "en": {kind: kind.value for kind in NoteKind},
    "ka": {
        NoteKind.HYPHEN: "გადატანა",
        NoteKind.HEADING: "სათაურები",
        NoteKind.HEADER_FOOTER: "კოლონტიტული",
        NoteKind.FOOTNOTE: "სქოლიო",
        NoteKind.METADATA: "მონაცემები",
        NoteKind.VERSE: "ლექსი",
        NoteKind.IMAGE: "სურათი",
        NoteKind.TYPOGRAPHY: "პუნქტუაცია",
        NoteKind.OTHER: "სხვა",
    },
}

PAGE = {"en": "p.", "ka": "გვ. "}
NO_NOTES = {"en": "No uncertain decisions.", "ka": "გადასამოწმებელი გადაწყვეტილებები არ არის."}


# --- messages built from parts ----------------------------------------------

_FIELDS = {
    "en": {},
    "ka": {
        "title": "სათაური",
        "author": "ავტორი",
        "translator": "მთარგმნელი",
        "illustrator": "ილუსტრატორი",
        "digitizer": "ციფრული ვერსია",
        "isbn": "ISBN",
    },
}


def _source(p: dict[str, Any], lang: Lang) -> str:
    """Where a metadata value came from."""
    src = p["source"]
    if lang == "en":
        text = {
            "title_page": "title page",
            "file_name": "file name",
            "next_to_title": "file name, next to the title",
            "pdf_author": "the PDF's Author field (check: usually who made the file)",
        }.get(src, "")
        if src == "line":
            text = f"page {p['at']} ('{p['line']}')"
        elif src == "isbn":
            text = f"page {p['at']}"
        return text + (" (also on the title page)" if p.get("confirmed") else "")
    text = {
        "title_page": "თავფურცელი",
        "file_name": "ფაილის სახელი",
        "next_to_title": "ფაილის სახელი, სათაურის გვერდით",
        "pdf_author": "PDF-ის Author ველი (გადაამოწმეთ: ჩვეულებრივ, ფაილის შემქმნელია)",
    }.get(src, "")
    if src == "line":
        text = f"გვ. {p['at']} („{p['line']}“)"
    elif src == "isbn":
        text = f"გვ. {p['at']}"
    return text + (" (თავფურცელზეც წერია)" if p.get("confirmed") else "")


def _metadata(lang: Lang) -> Callable[[dict[str, Any]], str]:
    def render(p: dict[str, Any]) -> str:
        if lang == "en":
            return f"{p['field']} from {_source(p, lang)}"
        return f"{_FIELDS['ka'].get(p['field'], p['field'])} აღებულია: {_source(p, lang)}"

    return render


def _bookmarks(lang: Lang) -> Callable[[dict[str, Any]], str]:
    def render(p: dict[str, Any]) -> str:
        if lang == "en":
            parts = [f"{p['used']} used as chapters"]
            for count, what in (
                (p["scene"], 'scene breaks ("* * *")'),
                (p["title"], "the book's title"),
                (p["other"], "other levels"),
            ):
                if count:
                    parts.append(f"{count} ignored: {what}")
            return "bookmarks: " + "; ".join(parts)
        parts = [f"{p['used']} გამოყენებულია თავებად"]
        for count, what in (
            (p["scene"], "სცენის გამყოფი („* * *“)"),
            (p["title"], "წიგნის სათაური"),
            (p["other"], "სხვა დონე"),
        ):
            if count:
                parts.append(f"{count} უგულებელყოფილია: {what}")
        return "სანიშნეები: " + "; ".join(parts)

    return render


def _side(lang: Lang) -> Callable[[dict[str, Any]], str]:
    def render(p: dict[str, Any]) -> str:
        if lang == "en":
            return f"dropped {p['side']} line from {p['n']} pages (y≈{p['y']:.0f})"
        side = {"top": "ზედა", "bottom": "ქვედა"}.get(p["side"], p["side"])
        return f"{side} სტრიქონი მოშორდა {p['n']} გვერდიდან (y≈{p['y']:.0f})"

    return render


# --- the catalog ------------------------------------------------------------

MESSAGES: dict[str, dict[Lang, Template]] = {
    "bookmarks": {"en": _bookmarks("en"), "ka": _bookmarks("ka")},
    "bookmark.not_found": {
        "en": "bookmarked chapter title not found on its page: ignored",
        "ka": "სანიშნის სათაური თავის გვერდზე ვერ მოიძებნა: უგულებელყოფილია",
    },
    "contents": {
        "en": "chapters taken from the printed table of contents: {used} of {total} found "
        "(the list itself is left out)",
        "ka": "თავები აღებულია წიგნის სარჩევიდან: ნაპოვნია {used}, სულ {total} "
        "(თავად სია გამოტოვებულია)",
    },
    "contents.not_found": {
        "en": "listed in the printed table of contents, but not found in the text",
        "ka": "წიგნის სარჩევშია, მაგრამ ტექსტში ვერ მოიძებნა",
    },
    "dictionary": {
        "en": "dictionary: {n} letters became chapters",
        "ka": "ლექსიკონი: თავებად იქცა {n} ასო",
    },
    "chapter.label": {
        "en": "not a chapter: the same heading comes {n} times",
        "ka": "თავი არ არის: ეს სათაური {n}-ჯერ მეორდება",
    },
    "heading.no_words": {
        "en": "{n} large lines without words (formulas, signs) are not headings",
        "ka": "{n} დიდი სტრიქონი უსიტყვოდ (ფორმულა, ნიშნები): სათაური არ არის",
    },
    "chapter.too_many": {
        "en": "{n} headings of one size make chapters too short to be real: left as headings",
        "ka": "{n} ერთი ზომის სათაური ზედმეტად მოკლე თავებს ქმნის: დარჩა ქვესათაურებად",
    },
    "chapter.by_size": {
        "en": "chapter: same size as other chapter headings ({size}pt)",
        "ka": "თავი: იმავე ზომისაა, რაც სხვა თავების სათაურები ({size}pt)",
    },
    "heading.in_opening": {
        "en": "heading kept inside the opening section",
        "ka": "სათაური დარჩა შესავალ ნაწილში",
    },
    "heading.in_chapter": {
        "en": "heading kept inside its chapter",
        "ka": "სათაური დარჩა თავის შიგნით",
    },
    "chapters.none": {
        "en": "no chapter headings found: the book is one chapter",
        "ka": "თავების სათაურები ვერ მოიძებნა: წიგნი ერთი თავია",
    },
    "hyphen.kept_counts": {
        "en": "kept: '{hyphenated}' ×{n_hyphenated} vs '{joined}' ×{n_joined}",
        "ka": "დეფისი დარჩა: '{hyphenated}' ×{n_hyphenated}, '{joined}' ×{n_joined}",
    },
    "hyphen.kept_redup": {
        "en": "kept: reduplication",
        "ka": "დეფისი დარჩა: გაორმაგებული სიტყვა",
    },
    "hyphen.kept_compound": {
        "en": "kept: '{first}-' starts compounds elsewhere ('{example}')",
        "ka": "დეფისი დარჩა: '{first}-' სხვაგანაც იწყებს რთულ სიტყვას ('{example}')",
    },
    "hyphen.kept_dictionary": {
        "en": "kept: a known compound (compounds.txt)",
        "ka": "დეფისი დარჩა: ცნობილი რთული სიტყვაა (compounds.txt)",
    },
    "hyphen.joined_dictionary": {
        "en": "joined: '{joined}' is written as one word (compounds.txt)",
        "ka": "შეერთდა: '{joined}' ერთ სიტყვად იწერება (compounds.txt)",
    },
    "hyphen.kept_particle": {
        "en": "kept: '-{particle}' is always written with a hyphen",
        "ka": "დეფისი დარჩა: '-{particle}' ყოველთვის დეფისით იწერება",
    },
    "hyphen.unseen": {
        "en": "joined {n} splits not seen elsewhere in the book",
        "ka": "{n} გადატანილი სიტყვა შეერთდა (წიგნში სხვაგან არ გვხვდება)",
    },
    "image.small": {
        "en": "smaller than {size}pt: ornaments or lettering, left out",
        "ka": "{size}pt-ზე პატარაა: მორთულობა ან ასოები, გამოტოვებულია",
    },
    "image.spot": {
        "en": "kept as printed, as a picture: small diagrams, signs or numbers set out in space",
        "ka": "სურათად დატოვებულია ისე, როგორც დაბეჭდილია: პატარა ნახაზი, ნიშნები ან გაშლილი რიცხვები",
    },
    "image.repeated": {
        "en": "picture on {n} pages: page decoration, left out",
        "ka": "სურათი {n} გვერდზეა: გვერდის მორთულობა, გამოტოვებულია",
    },
    "image.floated": {
        "en": "text runs beside the picture: floated {side} at its paragraph's start",
        "ka": lambda p: "სურათის გვერდით ტექსტია: აბზაცის დასაწყისში, "
        + ("მარცხნივ" if p["side"] == "left" else "მარჯვნივ") + " მოთავსდა",
    },
    "image.initial": {
        "en": "small picture opening a paragraph: maybe a decorated initial letter, "
        "missing from the text - check the paragraph's first word",
        "ka": "აბზაცის დასაწყისში პატარა სურათია: შესაძლოა მორთული საწყისი ასოა, "
        "რომელიც ტექსტს აკლია - გადაამოწმეთ პირველი სიტყვა",
    },
    "image.background": {
        "en": "text printed over the picture: page background, left out",
        "ka": "სურათზე ტექსტია დაბეჭდილი: გვერდის ფონი, გამოტოვებულია",
    },
    "metadata": {"en": _metadata("en"), "ka": _metadata("ka")},
    "clean.edge": {"en": _side("en"), "ka": _side("ka")},
    "regions": {
        "en": "pages laid out in columns and boxes: read piece by piece "
        "({pictures} pictures, {tables} tables, {frames} boxes)",
        "ka": "გვერდები სვეტებად და ჩარჩოებად არის აწყობილი: ტექსტი ნაწილ-ნაწილ წავიკითხე "
        "({pictures} სურათი, {tables} ცხრილი, {frames} ჩარჩო)",
    },
    "formulas": {
        "en": "{n} formulas (fractions, roots, powers) kept as small pictures in the text",
        "ka": "{n} ფორმულა (წილადი, ფესვი, ხარისხი) ტექსტში პატარა სურათად დარჩა",
    },
    "clean.tab": {
        "en": "dropped a tab in the side margin ({n}x)",
        "ka": "მოშორდა გვერდის კიდეზე დაბეჭდილი ჩანართი ({n}-ჯერ)",
    },
    "clean.page_numbers": {
        "en": "dropped {n} page numbers",
        "ka": "მოშორდა {n} გვერდის ნომერი",
    },
    "verse.poem": {
        "en": "poem: {n} lines kept as verse",
        "ka": "ლექსი: {n} სტრიქონი დარჩა ლექსად",
    },
    "para.unindented_top": {
        "en": "unindented paragraph at page top: possible scene break, kept as paragraph",
        "ka": "შეუწეველი აბზაცი გვერდის თავში: შეიძლება სცენის გამყოფი იყოს, დარჩა აბზაცად",
    },
    "para.ragged": {
        "en": "paragraph breaks read from line ends; a paragraph whose last line "
        "is nearly full runs into the next one: check long paragraphs",
        "ka": "აბზაცები სტრიქონების დაბოლოებით განისაზღვრა; აბზაცი, რომლის ბოლო "
        "სტრიქონი თითქმის სავსეა, შემდეგს ერწყმის: გადახედეთ გრძელ აბზაცებს",
    },
    "titlepage.replaced": {
        "en": "PDF title page replaced by a generated one (--no-title-page keeps it)",
        "ka": "PDF-ის თავფურცელი ახლით შეიცვალა (--no-title-page ძველს ტოვებს)",
    },
    "spacing.joined": {
        "en": "letter-spaced word joined, kept as emphasis",
        "ka": "გაშლილად აკრეფილი სიტყვა შეერთდა, ხაზგასმა შენარჩუნდა",
    },
    "footnote.continued": {
        "en": "footnote {label} continues from the previous page: joined",
        "ka": "სქოლიო {label} წინა გვერდიდან გრძელდება: შეერთდა",
    },
    "text.unmapped": {
        "en": "{n} characters on {pages} page(s) have no Unicode mapping in the PDF "
        "and show as �: the text there is damaged (pages {sample})",
        "ka": "{n} სიმბოლოს ({pages} გვერდზე) PDF-ში Unicode შესაბამისობა არ აქვს და "
        "� ჩანს: იქ ტექსტი დაზიანებულია (გვერდები {sample})",
    },
    "typo.underscore_dash": {
        "en": "{n} × '_' standing for a dash: made '–'",
        "ka": "{n} × „_“ ტირის ნაცვლად: შეიცვალა „–“-ით",
    },
    "typo.underscore_minus": {
        "en": "{n} × '_' standing for a minus: made '−'",
        "ka": "{n} × „_“ მინუსის ნაცვლად: შეიცვალა „−“-ით",
    },
    "typo.split_word": {
        "en": "{n} × hyphen left inside a word the book writes whole elsewhere: removed",
        "ka": "{n} × სიტყვაში ჩარჩენილი დეფისი (სხვაგან წიგნში სიტყვა ერთად წერია): მოშორდა",
    },
    "typo.dash_split": {
        "en": "{n} × dash typed for a hyphen inside a word: word joined",
        "ka": "{n} × სიტყვის შიგნით დეფისის ნაცვლად აკრეფილი ტირე: სიტყვა შეერთდა",
    },
    "typo.figure_dash": {
        "en": "{n} × figure dash '‒': made '–', which e-reader fonts have",
        "ka": "{n} × „‒“ (figure dash): შეიცვალა „–“-ით, რომელიც წამკითხველების შრიფტებს აქვს",
    },
    "typo.hyphen_dash": {
        "en": "{n} × hyphen between spaces: made a dash '–'",
        "ka": "{n} × დეფისი ჰარებს შორის: შეიცვალა ტირით „–“",
    },
    "typo.dash_space": {
        "en": "{n} × dash glued to a word: space added",
        "ka": "{n} × სიტყვაზე მიწებებული ტირე: ჰარი დაემატა",
    },
    "typo.spaces": {
        "en": "{n} × several spaces between words: made one",
        "ka": "{n} × რამდენიმე ჰარი სიტყვებს შორის: დარჩა ერთი",
    },
    "typo.space_punct": {
        "en": "{n} × space before punctuation: removed",
        "ka": "{n} × ჰარი სასვენი ნიშნის წინ: მოშორდა",
    },
    "typo.quotes": {
        "en": "{n} × straight quote '\"': made Georgian „ or “",
        "ka": "{n} × სწორი ბრჭყალი „\"“: შეიცვალა ქართულით („ ან “)",
    },
    "typo.quotes_unsure": {
        "en": "{n} × straight quote left as it is: can't tell if it opens or closes - check",
        "ka": "{n} × სწორი ბრჭყალი დარჩა როგორც იყო: ვერ გაირკვა, იხსნება თუ იხურება - გადაამოწმეთ",
    },
    "text.font_table": {
        "en": "the PDF names {n} letters of this font wrongly (სამხრეთ read as რამცრეთ): "
        "read from the font itself instead",
        "ka": "PDF ამ შრიფტის {n} ასოს არასწორად აღნიშნავს (სამხრეთ იკითხება როგორც "
        "რამცრეთ): ასოები თავად შრიფტიდან წაიკითხა",
    },
    "legacy.fonts": {
        "en": "pre-Unicode Georgian font: text translated to Unicode",
        "ka": "ძველი (Unicode-მდელი) ქართული შრიფტი: ტექსტი Unicode-ში გადავიდა",
    },
    "legacy.unknown": {
        "en": "old Georgian font this program doesn't know ({fonts}): its text stayed in the wrong letters "
        "and can't be read",
        "ka": "ძველი ქართული შრიფტი, რომელსაც პროგრამა არ იცნობს ({fonts}): ტექსტი სხვა ასოებით დარჩა "
        "და არ იკითხება",
    },
    "play.detected": {
        "en": lambda p: f"play: {p['speeches']} speeches by {p['speakers']} speakers, "
        + ("speaker on a line of its own" if p["style"] == "own" else "speaker opening the speech"),
        "ka": lambda p: f"პიესა: {p['speeches']} რეპლიკა, {p['speakers']} მოქმედი პირი, "
        + ("სახელი ცალკე სტრიქონზე" if p["style"] == "own" else "სახელი რეპლიკის დასაწყისში"),
    },
    "footnote.linked": {
        "en": "linked {n} footnotes to their markers",
        "ka": "{n} სქოლიო დაუკავშირდა თავის ნიშანს",
    },
}

# Contexts that are generated text, not a quote from the book.
CONTEXTS: dict[str, dict[Lang, Template]] = {
    "bookmarks": {"en": "{total} bookmarks", "ka": "{total} სანიშნე"},
    "image.small": {"en": "{count} picture(s)", "ka": "{count} სურათი"},
    "image.spot": {"en": "{count} place(s)", "ka": "{count} ადგილი"},
    "para.ragged": {
        "en": "ragged-right text, no indents",
        "ka": "მარჯვნივ გაუსწორებელი ტექსტი, შეწევის გარეშე",
    },
    "titlepage.replaced": {"en": "{n} paragraph(s)", "ka": "{n} აბზაცი"},
}


def render(table: dict[str, dict[Lang, Template]], key: str, params: dict[str, Any], lang: Lang) -> str:
    template = table[key][lang]
    return template(params) if callable(template) else template.format(**params)


def note(page: int, kind: NoteKind, key: str, context: str | None = None, **params: Any) -> Note:
    """A Note for message `key`; `context` defaults to the key's generated context."""
    if context is None:
        context = render(CONTEXTS, key, params, "en")
    return Note(
        page=page,
        kind=kind,
        context=context,
        decision=render(MESSAGES, key, params, "en"),
        key=key,
        params=tuple(sorted(params.items())),
    )


def decision(n: Note, lang: Lang) -> str:
    return render(MESSAGES, n.key, dict(n.params), lang) if n.key else n.decision


def context(n: Note, lang: Lang) -> str:
    return render(CONTEXTS, n.key, dict(n.params), lang) if n.key in CONTEXTS else n.context
