from __future__ import annotations

import io
import zipfile

from geo_pdf2epub.metadata import (
    Metadata,
    find_credits,
    find_isbn,
    find_title_page,
    nominative,
    resolve,
    valid_isbn,
)
from geo_pdf2epub.models import PICTURE_FONT, NoteKind, RawLine
from geo_pdf2epub.pipeline import convert_lines


def line(page: int, y: float, text: str, size: float = 12.0) -> RawLine:
    return RawLine(page=page, text=text, x0=60, y0=y, x1=340, y1=y + size, font_size=size, font="f")


def body_page(page: int) -> list[RawLine]:
    return [line(page, 30 + 18 * k, f"ტექსტი გვერდზე {page} და სტრიქონი {k}") for k in range(25)]


def celine_title_page() -> list[RawLine]:
    return [
        line(1, 30, "ლუი-ფერდინანდ სელინი", 20),
        line(1, 238, "სიკვდილი", 48),
        line(1, 309, "კრედიტით", 48),
        line(1, 527, "ფრანგულიდან თარგმნა მერაბ ფიფიამ"),
        line(1, 544, "ციფრულ ფაილზე იმუშავა ნინი არაბულმა"),
    ]


def decisions(notes: list) -> dict[str, str]:  # type: ignore[type-arg]
    return {n.decision.split(" from ")[0]: n.decision.split(" from ", 1)[1] for n in notes}


# --- helpers ----------------------------------------------------------------


def test_nominative_from_ergative() -> None:
    assert nominative("გიორგი ხარაიშვილმა") == "გიორგი ხარაიშვილი"
    assert nominative("მერაბ ფიფიამ") == "მერაბ ფიფია"
    assert nominative("თამარ კვიჟინაძემ") == "თამარ კვიჟინაძე"
    assert nominative("ნინი არაბულმა") == "ნინი არაბული"


def test_valid_isbn() -> None:
    assert valid_isbn("978-0-306-40615-7")
    assert valid_isbn("0-306-40615-2")
    assert valid_isbn("0-8044-2957-X")
    assert not valid_isbn("978-0-306-40615-8")  # wrong check digit
    assert not valid_isbn("12345")


def test_find_isbn_in_book() -> None:
    lines = [*body_page(0), line(5, 500, "ISBN 978-0-306-40615-7"), line(6, 500, "ISBN 978-0-306-40615-8")]
    assert find_isbn(lines) == ("978-0-306-40615-7", 5)
    assert find_isbn(body_page(0)) is None


# --- title page -------------------------------------------------------------


def test_title_page_headings_and_credits() -> None:
    tp = find_title_page([*celine_title_page(), *body_page(2), *body_page(3)])
    assert tp is not None
    assert tp.page == 1
    assert tp.headings == ["სიკვდილი კრედიტით", "ლუი-ფერდინანდ სელინი"]


def names(lines: list[RawLine]) -> dict[str, str]:
    return {role: c.name for role, c in find_credits(lines).items()}


def test_credits_with_a_verb_are_in_the_ergative_case() -> None:
    assert names(celine_title_page()) == {"translator": "მერაბ ფიფია", "digitizer": "ნინი არაბული"}


def test_credits_with_a_label_and_no_readable_title_page() -> None:
    # Alice: the title is WordArt (pictures), only the credits are text.
    lines = [
        line(1, 457, "მთარგმნელი : ელგუჯა მაღრაძე"),
        line(1, 473, "ილუსტრატორი: ჯონ ტენიელი"),
        *body_page(2),
    ]
    assert find_title_page(lines) is None
    assert names(lines) == {"translator": "ელგუჯა მაღრაძე", "illustrator": "ჯონ ტენიელი"}
    meta, notes = resolve(lines, Metadata(), "ლუის კეროლი - ალისა საოცრებათა ქვეყანაში")
    assert (meta.translator, meta.illustrator) == ("ელგუჯა მაღრაძე", "ჯონ ტენიელი")
    assert decisions(notes)["illustrator"] == "page 2 ('ილუსტრატორი: ჯონ ტენიელი')"


def test_credit_words_in_running_text_are_not_credits() -> None:
    lines = [line(0, 30, "მან თარგმნა ეს წიგნი და შემდეგ ბევრი სხვაც გამოსცა ქართულად."), *body_page(0)]
    assert names(lines) == {}
    late = [*body_page(0), *body_page(1), *body_page(2), line(3, 30, "მთარგმნელი: ვინმე")]
    assert names(late) == {}  # only the first pages hold credits


def test_chapter_start_page_is_not_a_title_page() -> None:
    page = [line(0, 20, "თავი I", 22), *body_page(0)]
    assert find_title_page([*page, *body_page(1)]) is None



def epigraph_page(page: int) -> list[RawLine]:
    """Correspondent: "* * *" in 20pt over a Joan Didion passage in 14pt."""
    return [
        line(page, 213, "* * *", 20),
        line(page, 255, "ის, რაც საკუთარ თავს მოვუტანე, მხოლოდ ჩემია, თუმცა,", 14),
        line(page, 276, "სულის სიმშვიდეს დიდად ვერ უწოდებს ადამიანი ჩვენი უმრავლე-", 14),
        line(page, 297, "სობა თითქოს არ ცხოვრობს დრამატულად, მაგრამ საბოლოოდ,", 14),
        line(page, 318, "მაინც აღმოჩნდება, რომ ბევრ თავისებურებას და სულიერ ომს გა-", 14),
        line(page, 339, "დაურჩა.", 14),
        line(page, 378, "ჯოან დიდიონი,"),
    ]


def test_ornament_and_epigraph_are_not_a_title_page() -> None:
    lines = [*epigraph_page(0), *body_page(1)]
    assert find_title_page(lines) is None
    meta, _ = resolve(lines, Metadata(), "ვირჯინია ევანსი – კორესპონდენტი")
    assert (meta.title, meta.author) == ("კორესპონდენტი", "ვირჯინია ევანსი")


# --- resolve ----------------------------------------------------------------


def test_author_is_the_file_name_part_next_to_the_title() -> None:
    lines = [*celine_title_page(), *body_page(2)]
    meta, notes = resolve(lines, Metadata(), "ლუი-ფერდინანდ სელინი - სიკვდილი კრედიტით")
    assert (meta.title, meta.author) == ("სიკვდილი კრედიტით", "ლუი-ფერდინანდ სელინი")
    assert decisions(notes)["author"] == "file name, next to the title (also on the title page)"


def test_title_author_order_in_file_name_does_not_matter() -> None:
    lines = [*celine_title_page(), *body_page(2)]
    meta, _ = resolve(lines, Metadata(), "სიკვდილი კრედიტით - ლუი-ფერდინანდ სელინი")
    assert (meta.title, meta.author) == ("სიკვდილი კრედიტით", "ლუი-ფერდინანდ სელინი")


def test_file_name_wins_over_a_title_set_in_several_sizes() -> None:
    # Strout: the title's two words in two sizes, the author smaller still.
    lines = [
        line(2, 86, "ელიზაბეტ სტრაუტი", 22),
        line(2, 160, "ოლივ", 26),
        line(2, 202, "კიტერიჯი", 36),
        line(2, 525, "თარგმნა სალომე ჩიტაძემ"),
        *body_page(3),
    ]
    meta, notes = resolve(lines, Metadata(), "ელიზაბეტ სტრაუტი – ოლივ კიტერიჯი ")
    assert (meta.title, meta.author) == ("ოლივ კიტერიჯი", "ელიზაბეტ სტრაუტი")
    assert decisions(notes)["title"] == "file name"


def test_file_name_wins_when_the_author_shares_the_titles_size() -> None:
    # Carroll: the author and the title's first line both in 36 pt.
    lines = [
        line(2, 52, "ლუის კეროლი", 36),
        line(2, 189, "სარკისმიღმეთი", 36),
        line(2, 240, "და", 28),
        line(2, 281, "რა იხილა იქ ელისმა", 28),
        *body_page(3),
    ]
    meta, _ = resolve(lines, Metadata(), "ლუის კეროლი - სარკისმიღმეთი და რა იხილა იქ ელისმა ")
    assert (meta.title, meta.author) == ("სარკისმიღმეთი და რა იხილა იქ ელისმა", "ლუის კეროლი")


def test_title_page_gives_the_printed_form_of_the_file_names_title() -> None:
    # A file name can't hold "?"; the title page's matching line can.
    lines = [line(1, 30, "ავტორი", 20), line(1, 200, "ვინ არის?", 48), *body_page(2)]
    meta, _ = resolve(lines, Metadata(), "ავტორი - ვინ არის")
    assert (meta.title, meta.author) == ("ვინ არის?", "ავტორი")


def test_given_title_picks_the_author_from_the_file_name() -> None:
    # No title page at all: knowing the title is enough.
    meta, notes = resolve(body_page(0), Metadata(title="სიყვარული"), "სიყვარული - ჰანე ოშტავიკი")
    assert meta.author == "ჰანე ოშტავიკი"
    assert decisions(notes)["author"] == "file name, next to the title"


def test_author_set_larger_than_title_is_fixed_by_giving_the_title() -> None:
    lines = [line(1, 30, "როჯერ ზელაზნი", 48), line(1, 200, "სინათლის მეუფე", 20), *body_page(2)]
    meta, _ = resolve(lines, Metadata(title="სინათლის მეუფე"), "როჯერ ზელაზნი - სინათლის მეუფე")
    assert meta.author == "როჯერ ზელაზნი"


def test_without_file_name_author_is_second_title_page_line() -> None:
    meta, notes = resolve([*celine_title_page(), *body_page(2)], Metadata(), "")
    assert meta.author == "ლუი-ფერდინანდ სელინი"
    assert decisions(notes)["author"] == "title page"


def test_unreadable_title_page_falls_back_to_file_name() -> None:
    meta, notes = resolve([*body_page(2), *body_page(3)], Metadata(), "ჰანე ოშტავიკი – სიყვარული ")
    assert (meta.title, meta.author) == ("სიყვარული", "ჰანე ოშტავიკი")
    assert decisions(notes)["title"] == "file name"



def test_words_drawn_as_pictures_are_not_a_title_page() -> None:
    # Tolkien: a map's caption, drawn as a picture, on a page of its own.
    caption = RawLine(page=1, text="შუახმელეთის რუკა", x0=134, y0=118, x1=294, y1=141,
                      font_size=20.3, font=PICTURE_FONT)
    meta, notes = resolve([caption, *body_page(2), *body_page(3)], Metadata(),
                          "ჯ.რ.რ. ტოლკინი – ბეჭდების მბრძანებელი. მეფის დაბრუნება")
    assert meta.title == "ბეჭდების მბრძანებელი. მეფის დაბრუნება"
    assert decisions(notes)["title"] == "file name"

def test_given_values_win() -> None:
    lines = [*celine_title_page(), *body_page(2)]
    meta, notes = resolve(lines, Metadata(author="სელინი", digitizer="სხვა"), "x - y")
    assert (meta.author, meta.digitizer) == ("სელინი", "სხვა")
    assert "author" not in decisions(notes) and "digitizer" not in decisions(notes)
    assert all(n.kind == NoteKind.METADATA for n in notes)


def test_digitizer_from_title_page_then_pdf_author() -> None:
    lines = [*celine_title_page(), *body_page(2)]
    meta, _ = resolve(lines, Metadata(), "", pdf_author="სხვა ვინმე")
    assert meta.digitizer == "ნინი არაბული"  # the title page credit wins

    meta, notes = resolve(body_page(0), Metadata(), "ავტორი - წიგნი", pdf_author="Nino Mtvarelashvili")
    assert meta.digitizer == "Nino Mtvarelashvili"
    assert "PDF's Author field" in decisions(notes)["digitizer"]


def test_pdf_author_that_is_the_author_is_not_a_digitizer() -> None:
    meta, _ = resolve(body_page(0), Metadata(), "ჰანე ოშტავიკი - სიყვარული", pdf_author="ჰანე ოშტავიკი")
    assert meta.digitizer is None


# --- identifier and EPUB ----------------------------------------------------


def test_identifier_is_isbn_or_stable_uuid() -> None:
    a = Metadata(title="სიყვარული", author="ჰანე ოშტავიკი")
    assert a.identifier() == Metadata(title="სიყვარული", author="ჰანე ოშტავიკი").identifier()
    assert a.identifier().startswith("urn:uuid:")
    assert a.identifier() != Metadata(title="სხვა", author="ჰანე ოშტავიკი").identifier()
    assert Metadata(isbn="978-0-306-40615-7").identifier() == "urn:isbn:9780306406157"


def test_epub_metadata() -> None:
    lines = [*celine_title_page(), *body_page(2), line(3, 500, "ISBN 978-0-306-40615-7")]
    meta = Metadata(publisher="მკითხველთა ლიგა", date="2025", illustrator="ჯონ ტენიელი")
    result = convert_lines(lines, meta=meta, filename="ლუი-ფერდინანდ სელინი - სიკვდილი კრედიტით")
    with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
        opf = z.read("EPUB/content.opf").decode()
    assert '<dc:identifier id="id">urn:isbn:9780306406157</dc:identifier>' in opf
    assert "<dc:title>სიკვდილი კრედიტით</dc:title>" in opf
    assert '<dc:creator id="author">ლუი-ფერდინანდ სელინი</dc:creator>' in opf
    assert '<dc:contributor id="translator">მერაბ ფიფია</dc:contributor>' in opf
    assert '<meta refines="#translator" property="role" scheme="marc:relators">trl</meta>' in opf
    assert '<dc:contributor id="digitizer">ნინი არაბული</dc:contributor>' in opf
    assert '<meta refines="#digitizer" property="role" scheme="marc:relators">trc</meta>' in opf
    assert '<dc:contributor id="illustrator">ჯონ ტენიელი</dc:contributor>' in opf
    assert '<meta refines="#illustrator" property="role" scheme="marc:relators">ill</meta>' in opf
    assert "<dc:publisher>მკითხველთა ლიგა</dc:publisher>" in opf
    assert "<dc:date>2025</dc:date>" in opf


def test_email_in_the_pdf_author_field_is_not_a_digitizer() -> None:
    meta, _ = resolve(body_page(0), Metadata(), "ავტორი - წიგნი", pdf_author="someone@example.com")
    assert meta.digitizer is None
