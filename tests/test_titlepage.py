"""The generated title page, and dropping the PDF's own."""

from __future__ import annotations

import io
import zipfile

from geo_pdf2epub.epub import build_epub, title_page_html
from geo_pdf2epub.metadata import Metadata
from geo_pdf2epub.models import Chapter, Paragraph, ParagraphKind
from geo_pdf2epub.titlepage import drop_pdf_title_page

H, T, I = ParagraphKind.HEADING, ParagraphKind.TEXT, ParagraphKind.IMAGE
CELINE = Metadata(title="სიკვდილი კრედიტით", author="ლუი-ფერდინანდ სელინი",
                  translator="მერაბ ფიფია", digitizer="ნინი არაბული")


def opening(*paras: tuple[str, ParagraphKind, int]) -> Chapter:
    return Chapter("სიკვდილი კრედიტით", [Paragraph(t, page, kind) for t, kind, page in paras])


def test_pdf_title_page_is_dropped_but_the_dedication_stays() -> None:
    first = opening(
        ("ლუი-ფერდინანდ სელინი", H, 1),
        ("სიკვდილი კრედიტით", H, 1),
        ("images/image_0021.png", I, 1),  # publisher's logo
        ("ფრანგულიდან თარგმნა მერაბ ფიფიამ", T, 1),
        ("ციფრულ ფაილზე იმუშავა ნინი არაბულმა", T, 1),
        ("ეძღვნება ლუსიენ დეკავს", T, 2),
    )
    chapters, notes = drop_pdf_title_page([first, Chapter("თავი I", [Paragraph("ა", 3)])], CELINE)
    assert [p.text for p in chapters[0].paragraphs] == ["ეძღვნება ლუსიენ დეკავს"]
    assert "replaced by a generated one" in notes[0].decision


def test_emptied_opening_section_is_removed() -> None:
    # Alice: only credits and the logo are text on the title page.
    first = opening(("მთარგმნელი : ელგუჯა მაღრაძე", T, 1), ("ილუსტრატორი: ჯონ ტენიელი", T, 1),
                    ("images/image_0048.jpg", I, 1))
    chapters, _ = drop_pdf_title_page([first, Chapter("თავი I", [Paragraph("ა", 2)])], CELINE)
    assert [ch.title for ch in chapters] == ["თავი I"]


def test_page_with_other_text_keeps_the_text() -> None:
    # The title page and the story share the page: only the title goes.
    first = opening(("სიკვდილი კრედიტით", H, 0), ("ერთგული და უღალატო მეგობარი.", T, 0))
    chapters, _ = drop_pdf_title_page([first], CELINE)
    assert [p.text for p in chapters[0].paragraphs] == ["ერთგული და უღალატო მეგობარი."]


def test_title_later_in_the_opening_is_kept() -> None:
    # Céline: the title again after the dedication, as a half-title: it stays.
    first = opening(("ეძღვნება ლუსიენ დეკავს", T, 2), ("სიკვდილი კრედიტით", H, 2))
    chapters, notes = drop_pdf_title_page([first], CELINE)
    assert chapters == [first] and notes == []


def test_title_page_html() -> None:
    meta = Metadata(title="ალისა", author="ლუის კეროლი", translator="ელგუჯა მაღრაძე",
                    illustrator="ჯონ ტენიელი", publisher="მკითხველთა ლიგა", date="2023")
    html = title_page_html("ალისა", meta)
    assert html.splitlines()[1:-1] == [
        '<p class="author">ლუის კეროლი</p>',
        "<h1>ალისა</h1>",
        '<p class="credit">მთარგმნელი: ელგუჯა მაღრაძე</p>',
        '<p class="credit">ილუსტრატორი: ჯონ ტენიელი</p>',
        '<p class="publisher">მკითხველთა ლიგა, 2023</p>',
    ]


def test_title_page_comes_first_and_stays_out_of_the_toc() -> None:
    book = build_epub([Chapter("თავი I", [Paragraph("ა", 0)])], title="ალისა",
                      meta=Metadata(title="ალისა"), title_page=True)
    with zipfile.ZipFile(io.BytesIO(book)) as z:
        opf = z.read("EPUB/content.opf").decode()
        nav = z.read("EPUB/nav.xhtml").decode()
    spine = [ln.strip() for ln in opf.splitlines() if "<itemref" in ln]
    assert spine[:2] == ['<itemref idref="titlepage"/>', '<itemref idref="nav"/>']
    assert "title.xhtml" not in nav


def test_title_and_author_go_when_the_story_starts_on_the_title_page() -> None:
    # Cortázar: title, author, dedication and the first paragraphs on page 1.
    meta = Metadata(title="კატების ორიენტაცია", author="ხულიო კორტასარი")
    first = Chapter("კატების ორიენტაცია", [
        Paragraph("ხულიო კორტასარი", 0, H),
        Paragraph("კატების ორიენტაცია", 0, H),
        Paragraph("ხუან სორიანოს", 0),
        Paragraph("როცა ალანა და ოსირისი მიმზერენ...", 0),
    ])
    chapters, notes = drop_pdf_title_page([first], meta)
    assert [p.text for p in chapters[0].paragraphs] == ["ხუან სორიანოს", "როცა ალანა და ოსირისი მიმზერენ..."]
    assert len(notes) == 1


def test_credit_wrapped_over_two_paragraphs_goes_with_the_title_page() -> None:
    # Ørstavik: a title page of pictures, the digitizer's credit on two lines.
    meta = Metadata(title="სიყვარული", author="ჰანე ოშტავიკი")
    first = Chapter("სიყვარული", [
        Paragraph("თარგმნა თამარ კვიჟინაძემ", 1, H),
        Paragraph("ციფრული ფაილი მოამზადა", 1, ParagraphKind.VERSE),
        Paragraph("ეჩიტაშვილმა", 1, ParagraphKind.VERSE),
    ])
    chapters, _ = drop_pdf_title_page([first, Chapter("I", [Paragraph("ა", 2)])], meta)
    assert [ch.title for ch in chapters] == ["I"]
