"""Textbook pages read by regions: columns, boxes, pictures, tables, poems."""

from __future__ import annotations

from geo_pdf2epub import epub, regions
from geo_pdf2epub.models import Box, Chapter, Grid, PageShapes, Paragraph, ParagraphKind, RawLine, plain

K = ParagraphKind


def line(text: str, x0: float, y0: float, x1: float, size: float = 11, page: int = 0) -> RawLine:
    return RawLine(page=page, text=text, x0=x0, y0=y0, x1=x1, y1=y0 + size, font_size=size, font="f")


def column(word: str, x0: float, x1: float, y0: float = 100, rows: int = 8, page: int = 0) -> list[RawLine]:
    """A paragraph filling its column; the last line ends the sentence."""
    out = [line(f"{word} ტექსტი გრძელდება აქ და", x0, y0 + 15 * k, x1, page=page) for k in range(rows - 1)]
    return [*out, line(f"{word} დასრულდა.", x0, y0 + 15 * (rows - 1), x0 + 80, page=page)]


def built(lines: list[RawLine], *, pictures: tuple[Box, ...] = (), frames: tuple[Box, ...] = (),
          grids: tuple[Grid, ...] = ()) -> list[Paragraph]:
    shapes = {p: PageShapes(550, 780, pictures, frames, grids) for p in {ln.page for ln in lines}}
    return regions.build(lines, shapes, ()).paragraphs


def test_columns_are_read_one_after_the_other() -> None:
    left, right = column("მარცხენა", 50, 260), column("მარჯვენა", 290, 500)
    mixed = [ln for pair in zip(left, right) for ln in pair]
    paras = built(mixed)
    assert len(paras) == 2
    assert "მარჯვენა" not in paras[0].text and "მარცხენა" not in paras[1].text


def test_a_frame_is_a_box_of_its_own() -> None:
    lines = [*column("მთავარი", 50, 500), *column("ჩარჩო", 70, 480, y0=300, rows=3)]
    paras = built(lines, frames=((60, 290, 490, 350),))
    assert [bool(p.box) for p in paras] == [False, True]


def test_a_picture_and_a_table_keep_their_places() -> None:
    grid = Grid((50, 420, 300, 460), (("ა", "ბ"), ("1", "2")))
    lines = [*column("ზედა", 50, 500), *column("ქვედა", 50, 500, y0=500)]
    paras = built(lines, pictures=((100, 250, 400, 400),), grids=(grid,))
    assert [p.kind for p in paras] == [K.TEXT, K.IMAGE, K.TABLE, K.TEXT]
    assert paras[2].text == "ა\tბ\n1\t2"


def test_lettered_items_in_two_columns_follow_the_alphabet() -> None:
    rows = [line(f"{c}. 2 + {k}", 50 + 200 * (k % 2), 100 + 15 * (k // 2), 110 + 200 * (k % 2))
            for k, c in enumerate("ადბეგვ")]
    assert "".join(plain(p.text)[0] for p in built(rows)) == "აბგდევ"


def test_an_unfinished_sentence_goes_on_over_a_looser_line_gap() -> None:
    lines = [*column("ტექსტი", 50, 450, rows=9), line("10. რა ამტკიცებს იმას, რომ დიდებულები მეფე", 50, 260, 440),
             line("ერთგულნი იყვნენ?", 70, 280, 160)]
    assert built(lines)[-1].text.endswith("მეფე ერთგულნი იყვნენ?")


def test_short_lines_that_end_with_their_phrases_are_a_poem() -> None:
    poem = ["დამშეული კუდა-მელა", "ვენახში მიიპარება,", "მიცუნცულებს ნელა-ნელა,", "ღობე-ყორეს ეფარება.",
            "ბოლოს შეძვრა, ნახა კარი,", "მაგრამ აზრი კი წაუხდა,"]
    paras = built([line(t, 100, 100 + 15 * k, 210 + 7 * (k % 4) + k) for k, t in enumerate(poem)])
    assert [p.kind for p in paras] == [K.POEM]
    assert paras[0].text.count("\n") == 5


def test_only_books_laid_out_in_boxes_or_columns_are_read_by_regions() -> None:
    novel = [ln for p in range(5) for ln in column("რომანი", 50, 500, rows=30, page=p)]
    plain_pages = {p: PageShapes(550, 780) for p in range(5)}
    assert not regions.laid_out(novel, plain_pages)
    boxed = {p: PageShapes(550, 780, frames=((40, 90, 510, 300),)) for p in range(5)}
    assert regions.laid_out(novel, boxed)


def test_boxes_tables_and_captions_in_the_epub() -> None:
    paras = [Paragraph("ყუთი", 0, K.TEXT, box=1), Paragraph("ა\tბ", 0, K.TABLE, box=1), Paragraph("წარწერა", 0, K.CAPTION)]
    html = epub._chapter_html(Chapter("თავი", paras), {}, {})  # type: ignore[arg-type]
    assert html.index('<aside class="box">') < html.index("<td>ბ</td>") < html.index("</aside>")
    assert '<p class="caption">წარწერა</p>' in html
