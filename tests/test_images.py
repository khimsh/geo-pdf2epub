"""Pictures: extraction, which ones are kept, and where they go in the text."""

from __future__ import annotations

import io
import shutil
import subprocess
import zipfile
from pathlib import Path

import pymupdf
import pytest

from geo_pdf2epub import images
from geo_pdf2epub.epub import build_epub
from geo_pdf2epub.extract import extract_images
from geo_pdf2epub.models import Chapter, PageImage, Paragraph, ParagraphKind, RawLine, image_ref
from geo_pdf2epub.paragraphs import build_paragraphs
from geo_pdf2epub.pipeline import convert

LEFT, RIGHT, STEP = 36.0, 386.0, 16.0


def line(page: int, y: float, text: str, x0: float = LEFT, x1: float = RIGHT) -> RawLine:
    return RawLine(page=page, text=text, x0=x0, y0=y, x1=x1, y1=y + 11, font_size=11.0, font="f")


def picture(page: int, y0: float, y1: float, x0: float = LEFT, x1: float = RIGHT, key: int = 7) -> PageImage:
    return PageImage(page=page, x0=x0, y0=y0, x1=x1, y1=y1, key=key, data=b"jpg")


def pixmap(alpha: bool) -> pymupdf.Pixmap:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 40), alpha)
    pix.set_rect(pix.irect, (200, 80, 40, 128) if alpha else (200, 80, 40))
    return pix


def pdf_with_pictures() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=595)
    page.insert_image(pymupdf.Rect(36, 100, 386, 300), stream=pixmap(False).tobytes("jpeg"))
    page.insert_image(pymupdf.Rect(150, 350, 250, 450), pixmap=pixmap(True))
    return bytes(doc.tobytes())


# --- extraction -------------------------------------------------------------


def test_extract_keeps_jpeg_and_png_with_transparency() -> None:
    found = extract_images(pdf_with_pictures())
    assert [(img.ext, round(img.y0), round(img.width)) for img in found] == [
        ("jpg", 100, 300),  # aspect ratio kept inside the 350×200 box
        ("png", 367, 100),
    ]
    assert found[0].data.startswith(b"\xff\xd8")  # JPEG kept as it was
    png = pymupdf.Pixmap(found[1].data)
    assert png.alpha  # the soft mask became PNG transparency


# --- which pictures are kept ------------------------------------------------


def test_select_drops_ornaments_decoration_and_backgrounds() -> None:
    body = [line(p, 40 + STEP * k, "ტექსტი") for p in range(4) for k in range(20)]
    illustration = picture(1, 400, 550, key=1)
    lettering = picture(0, 50, 75, x0=100, x1=180, key=2)  # 25pt tall
    logo = [picture(p, 520, 590, x0=180, x1=240, key=3) for p in range(3)]
    background = picture(2, 30, 500, key=4)  # text printed over it
    kept, notes = images.select([lettering, illustration, *logo, background], body)
    assert kept == [illustration]
    decisions = [n.decision for n in notes]
    assert any("smaller than 40pt" in d for d in decisions)
    assert any("on 3 pages" in d for d in decisions)
    assert any("background" in d for d in decisions)


# --- where they go ----------------------------------------------------------


def test_text_below_a_picture_moves_up_to_one_line_spacing() -> None:
    lines = [line(0, 40 + STEP * k, f"სტრიქონი {k}") for k in range(5)]
    lines += [line(0, 460, "ქვემოთ")]
    moved, spots = images.close_gaps(lines, [picture(0, 130, 420)])
    assert moved[-1].y0 == pytest.approx(lines[4].y0 + STEP)
    assert spots[0][1] == pytest.approx(lines[4].y0 + 0.01)


def test_text_beside_a_picture_does_not_move() -> None:
    lines = [line(0, 40 + STEP * k, f"სტრიქონი {k}", x1=200) for k in range(10)]
    moved, _ = images.close_gaps(lines, [picture(0, 60, 150, x0=220)])
    assert moved == lines


def test_paragraph_around_a_picture_stays_whole_and_has_no_scene_break() -> None:
    # Narration, a picture mid-paragraph, the paragraph goes on below it.
    rows = [
        line(0, 40, "ალისა წყლის პირას დასთან ერთად უსაქმოდ ჯდომამ მოქანცა.", x0=53),
        line(0, 56, "ერთი-ორჯერ მის წიგნშიც ჩაიჭყიტა, მაგრამ შიგ არც სურათები"),
        line(0, 72, "იყო და არც დიალოგები, ასეთ წიგნს რა ფასი აქვს, იფიქრა"),
        line(0, 400, "მან და ისევ მდინარეს გახედა, სადაც არაფერი ხდებოდა"),
        line(0, 416, "საინტერესო, მზე აჭერდა და ყველაფერი ძილს ჰგვრიდა.", x1=300),
        line(0, 432, "ახალი აბზაცი იწყება აქ და გრძელდება მთელ სიგანეზე,", x0=53),
        line(0, 448, "როგორც ჩვეულებრივ ხდება.", x1=200),
    ]
    pic = picture(0, 90, 380)
    moved, spots = images.close_gaps(rows, [pic])
    paras, _ = build_paragraphs(moved)
    paras, files, _ = images.place(paras, spots, text_width=RIGHT - LEFT)
    assert [p.kind.value for p in paras] == ["text", "image", "text"]
    assert paras[0].text.endswith("ძილს ჰგვრიდა.")
    assert paras[1].text == pic.name
    assert files == [pic]  # full width: scale stays 1.0


def test_small_picture_keeps_its_width_and_one_file_per_picture() -> None:
    paras = [Paragraph("ა", 0, y0=40), Paragraph("ბ", 1, y0=40)]
    owl = picture(0, 100, 190, x0=278, x1=337)
    again = picture(1, 10, 100, x0=278, x1=337)
    out, files, _ = images.place(paras, [(owl, 40.01), (again, 0.0)], text_width=350)
    assert [p.kind.value for p in out] == ["text", "image", "image", "text"]
    assert [f.scale for f in files] == [0.17]


# --- EPUB -------------------------------------------------------------------


def test_epub_has_figure_and_image_file() -> None:
    owl = PageImage(page=0, x0=0, y0=0, x1=59, y1=87, key=347, data=b"\xff\xd8x", scale=0.17)
    chapter = Chapter(title="t", paragraphs=[Paragraph(owl.name, 0, ParagraphKind.IMAGE)])
    with zipfile.ZipFile(io.BytesIO(build_epub([chapter], title="t", images=[owl]))) as z:
        html = z.read("EPUB/chapter_001.xhtml").decode()
        opf = z.read("EPUB/content.opf").decode()
        assert z.read("EPUB/images/image_0347.jpg") == b"\xff\xd8x"
    assert '<figure class="image"><img src="images/image_0347.jpg" alt="" style="width: 17%"/></figure>' in html
    assert 'href="images/image_0347.jpg" id="image347" media-type="image/jpeg"' in opf


@pytest.mark.skipif(shutil.which("epubcheck") is None, reason="epubcheck not installed")
def test_book_with_pictures_passes_epubcheck(sample_pdf: bytes, tmp_path: Path) -> None:
    doc = pymupdf.open(stream=sample_pdf, filetype="pdf")
    page = doc.new_page(width=doc[1].rect.width, height=doc[1].rect.height)
    page.insert_image(pymupdf.Rect(36, 36, 300, 400), stream=pixmap(False).tobytes("jpeg"))
    book = tmp_path / "book.epub"
    result = convert(doc.tobytes(), title="ზღვის ხმა", author="ავტორი")
    assert sum(p.kind == ParagraphKind.IMAGE for c in result.chapters for p in c.paragraphs) == 1
    book.write_bytes(result.epub)
    run = subprocess.run([str(shutil.which("epubcheck")), str(book)], capture_output=True, text=True)
    assert "No errors or warnings detected." in run.stdout, run.stdout


# --- pictures with text beside them ------------------------------------------


def test_picture_beside_text_floats_into_that_paragraph() -> None:
    # Salome p.21: a picture across the page, then a story opening with a
    # decorated initial "დ" (a picture) and its text to the right.
    rows = [
        line(0, 40, "ბოლო სტრიქონი წინა ამბისა, რომელიც აქ მთავრდება.", x1=300),
        line(0, 460, "ძლიერნი სულნი", x0=214, x1=318),
        line(0, 525, "იახ, იყვნენ ადამიანები ძლიერი სულით, ამაყნი", x0=168),
        line(0, 538, "დაუდგომელნი. თავი ზე-კაცათ მიაჩნდათ, თვისი", x0=168),
        line(0, 551, "კანონათ, პიროვნების გამოჩენა უმაღლეს მიზნათ.", x0=168, x1=300),
        line(0, 600, "აზროვნებდენ არა წუთებით, წლობით იყვენ.", x0=53, x1=300),
    ]
    picture_above = picture(0, 263, 416, x0=160, x1=373, key=81)
    initial = picture(0, 524, 610, x0=76, x1=157, key=84)
    moved, spots = images.close_gaps(rows, [picture_above, initial])
    assert [(img.key, img.side) for img, _ in spots] == [(81, ""), (84, "left")]
    paras, _ = build_paragraphs(moved)
    paras, files, notes = images.place(paras, spots, text_width=RIGHT - LEFT)
    host = next(p for p in paras if "იახ" in p.text)
    assert host.text.startswith(image_ref(84) + "იახ, იყვნენ")
    assert [p.kind.value for p in paras].count("image") == 1  # only the wide one is a block
    assert {f.key for f in files} == {81, 84}
    assert [n.key for n in notes] == ["image.initial"]


def test_wide_picture_beside_text_stays_a_block() -> None:
    rows = [line(0, 40 + STEP * k, "ტექსტი გვერდით", x0=330) for k in range(8)]
    wide = picture(0, 40, 160, x0=36, x1=320)  # 81% of the text width
    moved, spots = images.close_gaps(rows, [wide])
    paras, _ = build_paragraphs(moved)
    paras, _, notes = images.place(paras, spots, text_width=RIGHT - LEFT)
    assert [p.kind.value for p in paras] == ["text", "image"]  # a block after its paragraph
    assert not any(image_ref(wide.key) in p.text for p in paras) and notes == []


def test_epub_renders_floated_picture_inside_its_paragraph() -> None:
    initial = PageImage(page=0, x0=76, y0=524, x1=157, y1=610, key=84, data=b"\x89PNG", ext="png",
                        scale=0.19, side="left")
    para = Paragraph(image_ref(84) + "იახ, იყვნენ ადამიანები", 0)
    with zipfile.ZipFile(io.BytesIO(build_epub([Chapter("t", [para])], title="t", images=[initial]))) as z:
        html = z.read("EPUB/chapter_001.xhtml").decode()
    assert ('<p><img class="float-left" src="images/image_0084.png" alt="" style="width: 19%"/>'
            "იახ, იყვნენ ადამიანები</p>") in html


def test_lines_that_wrap_around_a_picture_are_full_lines() -> None:
    rows = [line(0, 40 + STEP * k, "სრული სტრიქონი აქ") for k in range(20)]
    rows += [line(0, 40 + STEP * k, "სურათის გვერდით", x1=200) for k in range(20, 24)]
    rows += [line(0, 40 + STEP * 24, "ბოლო.", x1=90)]
    top = rows[20].y0
    moved, _ = images.close_gaps(rows, [picture(0, top, top + 5 * STEP, x0=210, x1=RIGHT)])
    assert all(abs(ln.x1 - RIGHT) < 1 for ln in moved[20:24])
    assert moved[24].x1 < RIGHT - 100  # still a short line


def test_a_picture_reaching_below_the_text_beside_it_is_no_scene_break() -> None:
    rows = [line(0, 40 + STEP * k, "სრული სტრიქონი აქ") for k in range(5)]
    rows += [line(0, 40 + STEP * 9, "შემდეგი აბზაცი")]
    pic = picture(0, rows[3].y0, rows[5].y0 - 2, x0=RIGHT + 5, x1=RIGHT + 80)
    moved, _ = images.close_gaps(rows, [pic])
    assert abs(moved[5].y0 - moved[4].y0 - STEP) < 0.1
