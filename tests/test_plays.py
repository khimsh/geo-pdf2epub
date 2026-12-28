"""Plays in three styles: Wilde's "სალომე", Williams, a Shakespeare edition."""

from __future__ import annotations

import io
import zipfile

from geo_pdf2epub import plays
from geo_pdf2epub.chapters import split_chapters
from geo_pdf2epub.epub import build_epub
from geo_pdf2epub.models import (
    BOLD_OFF,
    BOLD_ON,
    SPEAKER_OFF,
    SPEAKER_ON,
    Chapter,
    Paragraph,
    ParagraphKind,
    RawLine,
    plain,
)
from geo_pdf2epub.paragraphs import build_paragraphs


class Book:
    """Lines top to bottom, page after page, at a given margin and spacing."""

    def __init__(self, left: float, right: float, step: float, size: float, per_page: int = 40):
        self.left, self.right, self.step, self.size = left, right, step, size
        self.per_page, self.page, self.y = per_page, 0, 40.0
        self.lines: list[RawLine] = []

    def add(
        self,
        text: str,
        *,
        x0: float | None = None,
        full: bool = False,
        size: float | None = None,
        gap: float = 1.0,
        bold: bool = False,
    ) -> Book:
        if self.lines:
            self.y += self.step * gap
        if self.y > 40 + self.step * self.per_page:
            self.page, self.y = self.page + 1, 40.0
        left = self.left if x0 is None else x0
        x1 = self.right if full else min(self.right - 40, left + 6.5 * len(plain(text)))
        self.lines.append(
            RawLine(page=self.page, text=text, x0=left, y0=self.y, x1=x1, y1=self.y + 10,
                    font_size=size or self.size, font="f", bold=bold)
        )
        return self


def kinds_texts(paras: list[Paragraph]) -> list[tuple[str, str]]:
    return [(p.kind.value, plain(p.text)) for p in paras]


# --- Williams: plain names, paragraphs set off by space ---------------------


def williams() -> Book:
    b = Book(left=5, right=607, step=17.3, size=15)

    def para(*rows: str, full_first: bool = False) -> None:
        for k, row in enumerate(rows):
            b.add(row, gap=1.56 if k == 0 else 1.0, full=full_first and k < len(rows) - 1)

    para("ტრამვაი სახელად სურვილი")
    for n in range(6):
        para(f"ბლანში. მაშ, სულ ორი ოთახი გაქვთ, სტელა, და სააბაზანოც {n}", "ხომ ასეა?", full_first=True)
        para(f"სტელა. და სააბაზანოც, ბლანშ, ხომ ხედავ {n}.")
    para("ორივენი უხერხულად იცინიან.")
    para("კი, მაგრამ სტელა, მე სად დამაწვენ?")
    para("ბლანში (ჯდება) ამ გასაშლელზე?")
    para("სტელა. რა ამბავს, ბლანშ? (სახეზე განგაში დაეტყობა) ბლანში. რას და... ვიცი.")
    para("მატროსი. სად არის ბარი?")
    para("მატროსი. პაემანი მაქვს იქ.")
    para("სტელა სააბაზანოში გადის.")
    return b


def test_williams_speeches_directions_and_spoken_continuations() -> None:
    paras, notes = build_paragraphs(williams().lines)
    out = kinds_texts(paras)
    assert out[0] == ("text", "ტრამვაი სახელად სურვილი")
    assert out[1] == ("speech", "ბლანში. მაშ, სულ ორი ოთახი გაქვთ, სტელა, და სააბაზანოც 0 ხომ ასეა?")
    assert out[13:] == [
        ("stage", "ორივენი უხერხულად იცინიან."),
        ("speech", "კი, მაგრამ სტელა, მე სად დამაწვენ?"),  # she goes on after the direction
        ("speech", "ბლანში (ჯდება) ამ გასაშლელზე?"),
        ("speech", "სტელა. რა ამბავს, ბლანშ? (სახეზე განგაში დაეტყობა)"),  # two speeches run together
        ("speech", "ბლანში. რას და... ვიცი."),
        ("speech", "მატროსი. სად არის ბარი?"),  # a minor speaker, two speeches
        ("speech", "მატროსი. პაემანი მაქვს იქ."),
        ("stage", "სტელა სააბაზანოში გადის."),
    ]
    assert paras[1].text.startswith(f"{SPEAKER_ON}ბლანში.{SPEAKER_OFF} ")
    assert any(n.key == "play.detected" for n in notes)


# --- Salome: bold names, directions in smaller type ------------------------


def salome() -> Book:
    b = Book(left=48, right=467, step=13.4, size=10.3)
    b.add(f"{BOLD_ON}თარგმანი. დრამა ოსკარ უაილდისა{BOLD_OFF}", x0=177, bold=True)
    b.add("დიდი ტერასა ჰეროდეს სასახლეში.", x0=68, size=9.3)
    for n in range(6):
        b.add(f"{BOLD_ON}ჰეროდე.{BOLD_OFF} სადაა სალომე? რათ არ მოდის იგი ლხინზე, როცა მე ვთხოვე {n}", x0=68, full=True)
        b.add("მას ასე ძალიან?")
        b.add(f"{BOLD_ON}სალომე.{BOLD_OFF} მე არ მინდა, ტეტრარქ {n}.", x0=68)
    b.add("(შემოდის სალომე).", x0=68, size=9.3)
    b.add(f"{BOLD_ON}ჰეროდე.{BOLD_OFF} ეს ყვავილები თითქო ცეცხლისანი არიან, მათ ჩემი", x0=68, full=True)
    b.add("შუბლი დამიწვეს. (ჩამოიხევს თავიდან გვირგვინს).", size=9.3)
    b.add(f"{BOLD_ON}ნუბიელი.{BOLD_OFF} ჩემი მხარის ღმერთებს სისხლი უყვართ.", x0=68)
    return b


def test_salome_speeches_keep_small_type_directions_inside() -> None:
    paras, _ = build_paragraphs(salome().lines)
    out = kinds_texts(paras)
    assert out[:3] == [
        ("text", "თარგმანი. დრამა ოსკარ უაილდისა"),  # not a speech: the play hasn't begun
        ("stage", "დიდი ტერასა ჰეროდეს სასახლეში."),
        ("speech", "ჰეროდე. სადაა სალომე? რათ არ მოდის იგი ლხინზე, როცა მე ვთხოვე 0 მას ასე ძალიან?"),
    ]
    assert out[-3:] == [
        ("stage", "(შემოდის სალომე)."),
        ("speech", "ჰეროდე. ეს ყვავილები თითქო ცეცხლისანი არიან, მათ ჩემი "
                   "შუბლი დამიწვეს. (ჩამოიხევს თავიდან გვირგვინს)."),
        ("speech", "ნუბიელი. ჩემი მხარის ღმერთებს სისხლი უყვართ."),  # one speech, in bold
    ]


# --- Shakespeare: name on its own line, speeches in verse -------------------


def shakespeare() -> Book:
    b = Book(left=53, right=386, step=17.7, size=12)
    b.add("მოქმედნი პირნი:")
    b.add("ასისთავი.")
    b.add("ელჩი.")
    for n in range(5):
        b.add("ბერნარდო:").add("მანდ ვინა დგახარ?")
        b.add("ფრანცისკო:").add(f"დიდად გმადლობთ, რომ გამომცვალეთ დანიშნულს {n}")
        b.add("                              დროზედ;", x0=53)
        b.add("საშინლად მცივა და აქ დგომაც მომწყინდა კიდეც.")
    b.add("     (გადის)", size=10)
    b.add("ჰორაციო: მგონი, ისა ვარ.")
    b.add("ჰორაციო:").add("ეს რაღაც ჩვენება ისევ მოგეჩვენა?")
    return b


def test_shakespeare_verse_speeches_and_cast_list() -> None:
    paras, _ = build_paragraphs(shakespeare().lines)
    out = kinds_texts(paras)
    assert out[:3] == [("text", "მოქმედნი პირნი:"), ("text", "ასისთავი."), ("text", "ელჩი.")]
    assert out[3] == ("speech", "ბერნარდო:\nმანდ ვინა დგახარ?")
    assert out[4] == (
        "speech",
        "ფრანცისკო:\nდიდად გმადლობთ, რომ გამომცვალეთ დანიშნულს 0 დროზედ;\n"
        "საშინლად მცივა და აქ დგომაც მომწყინდა კიდეც.",
    )
    assert out[-3:] == [
        ("stage", "(გადის)"),
        ("speech", "ჰორაციო:\nმგონი, ისა ვარ."),
        ("speech", "ჰორაციო:\nეს რაღაც ჩვენება ისევ მოგეჩვენა?"),
    ]


# --- not a play -------------------------------------------------------------


def test_a_novel_with_dialogue_is_not_a_play() -> None:
    b = Book(left=36, right=386, step=16, size=11)
    for n in range(30):
        b.add(f"– ხომ არ იცით, როგორ დავაღწიოთ თავი ამ გუბეს? {n}", x0=53)
        b.add("ალისამ უპასუხა, თან მის დამშვიდებას ცდილობდა, მაგრამ ვერ", full=True)
        b.add("შეძლო.")
    assert plays.detect(b.lines, ended=lambda i: True) is None


# --- EPUB and chapters ------------------------------------------------------


def test_epub_renders_speakers_verse_and_directions() -> None:
    chapter = Chapter("სურათი I", [
        Paragraph(f"{SPEAKER_ON}ბლანში.{SPEAKER_OFF} ამ გასაშლელზე? (ჯდება)", 0, ParagraphKind.SPEECH),
        Paragraph(f"{SPEAKER_ON}ჰამლეტ:{SPEAKER_OFF}\nყოფნა თუ არყოფნა,\nაი, საკითხავი.", 0,
                  ParagraphKind.SPEECH),
        Paragraph("ორივენი უხერხულად იცინიან.", 0, ParagraphKind.STAGE),
    ])
    with zipfile.ZipFile(io.BytesIO(build_epub([chapter], title="t"))) as z:
        html = z.read("EPUB/chapter_001.xhtml").decode()
    assert ('<p class="speech"><b class="speaker">ბლანში.</b> ამ გასაშლელზე? <i>(ჯდება)</i></p>'
            in html)
    assert '<b class="speaker">ჰამლეტ:</b><br/>ყოფნა თუ არყოფნა,<br/>აი, საკითხავი.</p>' in html
    assert '<p class="stage">ორივენი უხერხულად იცინიან.</p>' in html


def test_scenes_nest_under_their_act() -> None:
    h, t = ParagraphKind.HEADING, ParagraphKind.TEXT
    paras = [Paragraph("მოქმედება მეორე", 0, h), Paragraph("სურათი I", 0, h), Paragraph("ა", 0, t),
             Paragraph("სურათი II", 1, h), Paragraph("ბ", 1, t),
             Paragraph("მოქმედება მესამე", 2, h), Paragraph("სურათი I", 2, h), Paragraph("გ", 2, t)]
    chapters, _ = split_chapters(paras, default_title="ჰამლეტი")
    assert [(c.title, c.level, len(c.paragraphs)) for c in chapters] == [
        ("მოქმედება მეორე", 1, 0),  # no text of its own: no file, its title goes above the scene
        ("სურათი I", 2, 1),
        ("სურათი II", 2, 1),
        ("მოქმედება მესამე", 1, 0),
        ("სურათი I", 2, 1),
    ]


def test_lettered_exercises_are_not_a_play() -> None:
    book = Book(36, 386, 16, 11)
    for _ in range(30):
        for letter in "აბგ":
            book.add(f"{letter}. 12 + 7 = 19;", x0=36)
    paras, _ = build_paragraphs(book.lines)
    assert not any(p.kind in (ParagraphKind.SPEECH, ParagraphKind.STAGE) for p in paras)
