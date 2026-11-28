from __future__ import annotations

import io
import zipfile

from geo_pdf2epub.metadata import Metadata, find_title_page, nominative, resolve
from geo_pdf2epub.models import NoteKind, RawLine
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


def test_nominative_from_ergative() -> None:
    assert nominative("გიორგი ხარაიშვილმა") == "გიორგი ხარაიშვილი"
    assert nominative("მერაბ ფიფიამ") == "მერაბ ფიფია"
    assert nominative("თამარ კვიჟინაძემ") == "თამარ კვიჟინაძე"


def test_title_page_title_author_translator() -> None:
    tp = find_title_page([*celine_title_page(), *body_page(2), *body_page(3)])
    assert tp is not None
    assert (tp.page, tp.title, tp.author, tp.translator) == (
        1,
        "სიკვდილი კრედიტით",
        "ლუი-ფერდინანდ სელინი",
        "მერაბ ფიფიამ",
    )


def test_chapter_start_page_is_not_a_title_page() -> None:
    # Large "თავი I" over a full page of text.
    page = [line(0, 20, "თავი I", 22), *body_page(0)]
    assert find_title_page([*page, *body_page(1)]) is None


def test_resolve_prefers_given_then_title_page_then_file_name() -> None:
    lines = [*celine_title_page(), *body_page(2)]
    meta, notes = resolve(lines, Metadata(author="სელინი"), "ფაილის ავტორი - ფაილის სათაური")
    assert (meta.title, meta.author, meta.translator) == (
        "სიკვდილი კრედიტით",  # title page beats file name
        "სელინი",  # given beats everything
        "მერაბ ფიფია",
    )
    assert [n.decision.split(" from ")[0] for n in notes] == ["title", "translator"]
    assert all(n.kind == NoteKind.METADATA for n in notes)


def test_resolve_falls_back_to_file_name() -> None:
    # An unreadable title page (WordArt): only body pages.
    meta, notes = resolve([*body_page(2), *body_page(3)], Metadata(), "ჰანე ოშტავიკი – სიყვარული ")
    assert (meta.title, meta.author) == ("სიყვარული", "ჰანე ოშტავიკი")
    assert {n.decision for n in notes} == {"title from file name", "author from file name"}


def test_file_name_fixes_swapped_title_page_roles() -> None:
    # Author printed larger than the title.
    lines = [line(1, 30, "როჯერ ზელაზნი", 48), line(1, 200, "სინათლის მეუფე", 20), *body_page(2)]
    meta, _ = resolve(lines, Metadata(), "როჯერ ზელაზნი - სინათლის მეუფე")
    assert (meta.title, meta.author) == ("სინათლის მეუფე", "როჯერ ზელაზნი")


def test_file_name_without_author() -> None:
    meta, _ = resolve(body_page(0), Metadata(), "წიგნი")
    assert (meta.title, meta.author) == ("წიგნი", None)


def test_identifier_is_stable_or_isbn() -> None:
    a = Metadata(title="სიყვარული", author="ჰანე ოშტავიკი")
    assert a.identifier() == Metadata(title="სიყვარული", author="ჰანე ოშტავიკი").identifier()
    assert a.identifier().startswith("urn:uuid:")
    assert a.identifier() != Metadata(title="სხვა", author="ჰანე ოშტავიკი").identifier()
    assert Metadata(isbn="978-9941-0-0000-0").identifier() == "urn:isbn:9789941000000"


def test_epub_metadata() -> None:
    lines = [*celine_title_page(), *body_page(2)]
    meta = Metadata(publisher="მკითხველთა ლიგა", date="2025")
    result = convert_lines(lines, meta=meta, filename="x - y")
    with zipfile.ZipFile(io.BytesIO(result.epub)) as z:
        opf = z.read("EPUB/content.opf").decode()
    assert "<dc:title>სიკვდილი კრედიტით</dc:title>" in opf
    assert '<dc:creator id="author">ლუი-ფერდინანდ სელინი</dc:creator>' in opf
    assert '<dc:contributor id="translator">მერაბ ფიფია</dc:contributor>' in opf
    assert '<meta refines="#translator" property="role" scheme="marc:relators">trl</meta>' in opf
    assert "<dc:publisher>მკითხველთა ლიგა</dc:publisher>" in opf
    assert "<dc:date>2025</dc:date>" in opf
    assert "urn:uuid:" in opf
