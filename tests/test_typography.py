from __future__ import annotations

import pytest

from geo_pdf2epub.models import (
    BOLD_OFF,
    BOLD_ON,
    ITALIC_OFF,
    ITALIC_ON,
    Footnote,
    NoteKind,
    Paragraph,
    ParagraphKind,
    footnote_ref,
)
from geo_pdf2epub.typography import fix


def fixed(text: str) -> str:
    paras, _, _ = fix([Paragraph(text, 0)], [])
    return paras[0].text


@pytest.mark.parametrize(
    ("before", "after"),
    [
        # "_" for a dash (Akutagawa), mid-sentence and opening dialogue
        ("ღალატი...» _ წერდა", "ღალატი...» – წერდა"),
        ("_ ყველაფერი, რაც", "– ყველაფერი, რაც"),
        # figure dash (Alice)
        ("‒ ოჰ, ოჰ! თქვა ‒ სულ", "– ოჰ, ოჰ! თქვა – სულ"),
        # hyphen between spaces, also at a verse line's end
        ("ფრანგულად: - Ou est", "ფრანგულად: – Ou est"),
        ("მნიშვნელობას, -\nჰყვირიან", "მნიშვნელობას, –\nჰყვირიან"),
        # dash glued to the next word, or to the one before
        ("ბუშტი –ეს გახლდათ", "ბუშტი – ეს გახლდათ"),
        ("–ჰო! მართლა", "– ჰო! მართლა"),
        ("ჩვენის მეფისამ,–\nმაინც", "ჩვენის მეფისამ, –\nმაინც"),
        # spaces
        ("რომელიმე  ამ   კითხვაზე", "რომელიმე ამ კითხვაზე"),
        ("როზენკრანც ? როგორა", "როზენკრანც? როგორა"),
        ("თქმა მინდოდა :", "თქმა მინდოდა:"),
        # quotes
        ('მექაჩებოდა. "ექიმო, გამომყევით!"', "მექაჩებოდა. „ექიმო, გამომყევით!“"),
        ('რომ "შენობით" მიმართავენ', "რომ „შენობით“ მიმართავენ"),
    ],
)
def test_fixes(before: str, after: str) -> None:
    assert fixed(before) == after


@pytest.mark.parametrize(
    "text",
    [
        "ნელ-ნელა, ერთ-ერთი, XX-ე საუკუნე",  # hyphens inside words
        "1914–1918 წლებში",  # a range
        "ჰეროდე ანტიპა — ტეტრარქი",  # em dash, correct as it is
        " ...თურმე არ მოსულა",  # an ellipsis opening a phrase
        "„უკვე ქართული“ ბრჭყალები",
        "ერთი ჰარი, სწორად.",
    ],
)
def test_leaves_correct_text_alone(text: str) -> None:
    assert fixed(text) == text


def test_sees_through_style_markers() -> None:
    assert fixed(f'თქვა: {ITALIC_ON}"ექიმო"{ITALIC_OFF}') == f"თქვა: {ITALIC_ON}„ექიმო“{ITALIC_OFF}"
    assert fixed(f"{BOLD_ON}–ჰო!{BOLD_OFF}") == f"{BOLD_ON}– ჰო!{BOLD_OFF}"


def test_unclear_quote_is_left_and_counted() -> None:
    paras, _, notes = fix([Paragraph('არსებობს... " გარკვეული', 3)], [])
    assert paras[0].text == 'არსებობს... " გარკვეული'
    [unsure] = [n for n in notes if n.key == "typo.quotes_unsure"]
    assert unsure.page == 3 and dict(unsure.params)["n"] == 1


def test_one_note_per_rule_with_count_and_examples() -> None:
    paras = [Paragraph("ა _ ბ", 2), Paragraph("გ _ დ", 5), Paragraph("ე  ვ", 6)]
    _, _, notes = fix(paras, [])
    by_key = {n.key: n for n in notes}
    assert set(by_key) == {"typo.underscore_dash", "typo.spaces"}
    dash = by_key["typo.underscore_dash"]
    assert dash.kind == NoteKind.TYPOGRAPHY and dash.page == 2
    assert dict(dash.params)["n"] == 2
    assert dash.context == "ა _ ბ → ა – ბ; გ _ დ → გ – დ"
    assert dash.decision == "2 × '_' standing for a dash: made '–'"


def test_footnotes_are_fixed_and_pictures_are_not_touched() -> None:
    picture = Paragraph("images/image_0001.jpg", 0, ParagraphKind.IMAGE)
    note_text = Footnote(id=1, label="1", text='სიტყვა - "განმარტება"', page=0)
    paras, fns, _ = fix([picture], [note_text])
    assert paras[0].text == "images/image_0001.jpg"
    assert fns[0].text == "სიტყვა – „განმარტება“"


def test_examples_leave_out_footnote_markers_and_line_breaks() -> None:
    _, _, notes = fix([Paragraph(f"chatte?{footnote_ref(7)} - მისი\nსტრიქონი", 0)], [])
    assert notes[0].context == "chatte? - მისი / სტრიქონი → chatte? – მისი / სტრიქონი"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (f"კი_{ITALIC_ON}A{ITALIC_OFF}-ს აუცილებელი", f"კი – {ITALIC_ON}A{ITALIC_OFF}-ს აუცილებელი"),
        ("უდიდესი_არ გააჩნია", "უდიდესი – არ გააჩნია"),
        ("სიმრავლისა კი_0.", "სიმრავლისა კი – 0."),
        ("სიმრავლე_ E(y)", "სიმრავლე – E(y)"),
        ("7 და 9_კენტი", "7 და 9 – კენტი"),
        ("როცა a < 0 _ქვევით", "როცა a < 0 – ქვევით"),
        ("მონაკვეთი [_4; 5], _1,3", "მონაკვეთი [−4; 5], −1,3"),
        ("(1)_(4) ფორმულები, 4.24_4.26", "(1)–(4) ფორმულები, 4.24–4.26"),
        ("ნიშანი “_” აქვს", "ნიშანი “–” აქვს"),
        ("ა) ________", "ა) ________"),
        ("https://a.ge/x?utm_source=1 g_yRnFq", "https://a.ge/x?utm_source=1 g_yRnFq"),
    ],
)
def test_underscore_run_into_words_and_numbers(before: str, after: str) -> None:
    assert fixed(before) == after


def test_a_hyphen_left_inside_a_word_goes_when_the_book_writes_it_whole() -> None:
    def last(text: str, *book: str) -> str:
        return fix([Paragraph(t, 0) for t in (*book, text)], [])[0][-1].text

    whole = "ჩანაწერი და ჩანაწერი, ჩანაწერი."
    assert last("ჩანაწე-რი მოყვანილია", whole) == "ჩანაწერი მოყვანილია"
    assert last("ჩანაწე-რი მოყვანილია") == "ჩანაწე-რი მოყვანილია"  # no evidence
    assert last("წვე-ნი, წვე-ნი!", "წვენი წვენი წვენი") == "წვე-ნი, წვე-ნი!"  # drawn out in a song
    assert last("თვალ-ყურს", "თვალყურს თვალყურს თვალყურს ყურს") == "თვალ-ყურს"
    assert last("ალთა-ბალთა", "ალთაბალთა ალთაბალთა ალთაბალთა") == "ალთა-ბალთა"
    assert last("ალთა-ბალთას", "ალთაბალთას ალთაბალთას ალთაბალთას") == "ალთა-ბალთას"
    assert last("მთელი ძალ_ღონით", "ძალ-ღონით") == "მთელი ძალ-ღონით"


def test_a_dash_typed_for_a_hyphen_joins_the_word_it_splits() -> None:
    def last(text: str, *book: str) -> str:
        return fix([Paragraph(t, 0) for t in (*book, text)], [])[0][-1].text

    assert last("ჩემი მეგობ– რები ისევე", "მეგობრები") == "ჩემი მეგობრები ისევე"
    assert last(f"{ITALIC_ON}მეგობ–{ITALIC_OFF} {ITALIC_ON}რები{ITALIC_OFF}", "მეგობრები") == (
        f"{ITALIC_ON}მეგობ{ITALIC_OFF}{ITALIC_ON}რები{ITALIC_OFF}"
    )
    assert last("დაბრუნდი– მეთქი") == "დაბრუნდი-მეთქი"
    # A real dash: nothing shows a split, or the first part is a word.
    assert last("მარადმწვანეა– დაუმატა") == "მარადმწვანეა – დაუმატა"
    assert last("და– ბრძანა", "დაბრძანა და წავიდა") == "და – ბრძანა"
    # A book that keeps splitting words so is believed about an unseen one.
    habit = ("მეგობრები სიტყვები ფრთხილად", "მეგობ– რები, სიტ– ყვები, ფრთხი– ლად")
    assert last("ერთ ჭუჭრუტა– ნასაც", *habit) == "ერთ ჭუჭრუტანასაც"
