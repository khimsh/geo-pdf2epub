from __future__ import annotations

from geo_pdf2epub.hyphens import Dehyphenator, known_compounds
from geo_pdf2epub.models import NoteKind


def dehyph(*lines: str) -> Dehyphenator:
    return Dehyphenator.from_lines(lines)


def test_joins_when_whole_word_seen() -> None:
    d = dehyph("არასოდეს მივალთ")
    text, note = d.join("და არასო-", "დეს მივალთ.", page=3)
    assert text == "და არასოდეს მივალთ."
    assert note is None


def test_keeps_hyphen_when_hyphenated_word_seen() -> None:
    d = dehyph("ქალაქი ნელ-ნელა იძინებდა")
    text, note = d.join("და ნელ-", "ნელა წამოდგა.", page=3)
    assert text == "და ნელ-ნელა წამოდგა."
    assert note is not None and note.kind == NoteKind.HYPHEN
    assert note.context == "ნელ-|ნელა"


def test_more_frequent_form_wins() -> None:
    d = dehyph("შავგვრემანი შავგვრემანი შავ-გვრემანი")
    text, _ = d.join("შავ-", "გვრემანი კაცი", page=0)
    assert text == "შავგვრემანი კაცი"


def test_split_fragments_are_not_counted() -> None:
    # "ნელ-" / "ნელა" across lines must not count as evidence for "ნელა" etc.
    d = dehyph("და ნელ-", "ნელა წამოდგა")
    assert d.counts["ნელ"] == 0 and d.counts["ნელა"] == 0
    assert d.counts["წამოდგა"] == 1


def test_reduplication_keeps_hyphen() -> None:
    text, note = dehyph().join("ცალ-", "ცალკე იდგნენ", page=0)
    assert text == "ცალ-ცალკე იდგნენ"
    assert note is not None and note.decision == "kept: reduplication"


def test_short_repeated_syllable_is_not_reduplication() -> None:
    text, _ = dehyph().join("გო-", "გონა", page=0)
    assert text == "გოგონა"


def test_known_compound_prefix_keeps_hyphen() -> None:
    d = dehyph("სამხრეთ-აღმოსავლეთით წავიდა", "დასავლეთით")
    text, note = d.join("სამხრეთ-", "დასავლეთით", page=0)
    assert text == "სამხრეთ-დასავლეთით"
    assert note is not None


def test_unseen_split_is_joined_and_summarised() -> None:
    d = dehyph()
    text, note = d.join("ტელე-", "ვიზორსაც", page=4)
    assert text == "ტელევიზორსაც"
    assert note is None
    summary = d.summary()
    assert summary is not None and summary.page == 4
    assert summary.decision == "joined 1 splits not seen elsewhere in the book"


def test_hyphen_moved_to_next_line() -> None:
    d = dehyph("სამზარეულოში არიან")
    text, _ = d.join("ისინი სამზარეულ", "-ოში არიან", page=0)
    assert text == "ისინი სამზარეულოში არიან"


def test_no_hyphen_joins_with_space() -> None:
    assert dehyph().join("ერთი", "ორი", page=0) == ("ერთი ორი", None)


def test_soft_hyphen_always_joins() -> None:
    assert dehyph("ნელ-ნელა").join("ნელ­", "ნელა", page=0)[0] == "ნელნელა"


def test_non_georgian_break_keeps_hyphen() -> None:
    assert dehyph().join("XX-", "ე საუკუნე", page=0)[0] == "XX-ე საუკუნე"


def test_short_parts_that_are_words_are_joined() -> None:
    # "და-" starts "და-ძმა", and "დუმდა" is a word, but "დადუმდა" is one word.
    d = dehyph("და-ძმა იყვნენ", "ის დუმდა")
    assert d.join("ბოლოს და-", "დუმდა.", page=0)[0] == "ბოლოს დადუმდა."
    d = dehyph("ახალ-ახალი სიტყვები", "ზე")
    assert d.join("ახალ-", "ზე ფიქრობდა", page=0)[0] == "ახალზე ფიქრობდა"


def test_mtavruli_split_is_joined_using_lowercase_evidence() -> None:
    d = dehyph("ის სიყვარული იყო")
    assert d.join("ᲡᲘᲧᲕᲐ-", "ᲠᲣᲚᲘ", page=0)[0] == "ᲡᲘᲧᲕᲐᲠᲣᲚᲘ"


def test_latin_split_is_joined() -> None:
    assert dehyph().join("William Shake-", "speare", page=0)[0] == "William Shakespeare"


def test_latin_hyphenated_word_is_kept() -> None:
    d = dehyph("a well-known book")
    assert d.join("well-", "known", page=0)[0] == "well-known"


def test_known_compound_from_the_word_list_keeps_hyphen() -> None:
    # "ღამის" alone is a word, but both parts are short: only the list knows.
    d = dehyph("დღე-ჩიტი", "ღამის")
    text, note = d.join("მთელი დღე-", "ღამის განმავლობაში", page=0)
    assert text == "მთელი დღე-ღამის განმავლობაში"
    assert note is not None and note.decision == "kept: a known compound (compounds.txt)"


def test_book_evidence_beats_the_word_list() -> None:
    d = dehyph("დღეღამის რიტმი")
    assert d.join("დღე-", "ღამის", page=0)[0] == "დღეღამის"


def test_word_list_entries_are_well_formed() -> None:
    known = known_compounds()
    assert known["ჭკუა"] == ("გონებ",)
    assert all(first and all(stems) for first, stems in known.items())


def test_word_list_entry_without_hyphen_is_written_as_one() -> None:
    # "ბულ-|ბულს" looks like a repeated word, but ბულბული is one word.
    text, note = dehyph().join("მღეროდა ბულ-", "ბულს", page=0)
    assert text == "მღეროდა ბულბულს"
    assert note is not None and note.decision == "joined: 'ბულბულს' is written as one word (compounds.txt)"
    assert dehyph().join("წამ-", "წამებსა", page=0)[0] == "წამწამებსა"
    # The book's own evidence still wins.
    assert dehyph("ბულ-ბულს ბულ-ბულს").join("ბულ-", "ბულს", page=0)[0] == "ბულ-ბულს"


def test_quoting_particles_keep_their_hyphen() -> None:
    assert dehyph().join("იქნება-", "მეთქი", page=0)[0] == "იქნება-მეთქი"
    assert dehyph().join("მოვალ-", "თქო", page=0)[0] == "მოვალ-თქო"


def test_repeated_word_with_its_last_vowel_dropped() -> None:
    text, note = dehyph().join("ხტუნვა-", "ხტუნვით მიდიოდა", page=0)
    assert text == "ხტუნვა-ხტუნვით მიდიოდა"
    assert note is not None and note.decision == "kept: reduplication"
    # A short stem isn't enough: "გო-|გონა" stays one word.
    assert dehyph().join("გო-", "გონა", page=0)[0] == "გოგონა"


def test_word_list_reads_both_kinds_of_entries() -> None:
    from geo_pdf2epub.hyphens import known_whole

    assert "ბულბულ" in known_whole()
    assert known_compounds()["ორ"] == ("ორ",)
    assert all("-" not in w and " " not in w for w in known_whole())
