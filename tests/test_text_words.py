import random
import re
import unicodedata
from itertools import groupby

import pytest

from hymnstring.text import ABBREVIATIONS, TextError, TextLine, Word, expand, read_text

# Rule 9's table: each written form and its full spelling.
RULE_9 = [
    ("ⲡ̅ⲟ̅ⲥ̅", "ⲡ̀ϭⲟⲓⲥ"),
    ("ⲡⲟ̅ⲥ̅", "ⲡ̀ϭⲟⲓⲥ"),
    ("ⲟ̅ⲥ̅", "ϭⲟⲓⲥ"),
    ("ⲓⲏ̅ⲥ̅", "ⲓⲏⲥⲟⲩⲥ"),
    ("ⲡⲭ̅ⲥ̅", "ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ"),
    ("ⲭ̅ⲥ̅", "ⲭ̀ⲣⲓⲥⲧⲟⲥ"),
    ("ⲉ̅ⲑ̅ⲩ̅", "ⲉⲑⲟⲩⲁⲃ"),
    ("ⲁ̅ⲗ̅", "ⲁⲗⲗⲏⲗⲟⲩⲓⲁ"),
]


@pytest.mark.parametrize("written, full", RULE_9)
def test_each_written_form_in_rule_9_expands_to_its_full_spelling(written, full):
    assert expand(written) == full


@pytest.mark.parametrize("written, full", RULE_9)
def test_the_table_is_keyed_by_the_written_form(written, full):
    assert ABBREVIATIONS[written] == full


@pytest.mark.parametrize(
    "written, expanded",
    [
        ("ⲙ̀Ⲡⲟ̅ⲥ̅", "ⲙ̀Ⲡ̀ϭⲟⲓⲥ"),  # the longest entry, ⲡⲟ̅ⲥ̅, wins over ⲟ̅ⲥ̅
        ("ⲡⲉⲛⲟ̅ⲥ̅", "ⲡⲉⲛϭⲟⲓⲥ"),
        ("ⲑⲏⲉ̅ⲑ̅ⲩ̅", "ⲑⲏⲉⲑⲟⲩⲁⲃ"),
        ("Ⲡⲭ̅ⲥ̅", "Ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ"),  # the capital is kept
        ("Ⲧⲉⲛⲟ̅ⲥ̅", "Ⲧⲉⲛϭⲟⲓⲥ"),  # a capital before the abbreviation is not carried into it
        ("Ⲟ̅ⲥ̅", "Ϭⲟⲓⲥ"),  # a capital whose replacement starts in the other Coptic block
    ],
)
def test_letters_before_the_abbreviation_stay_and_its_capital_is_kept(written, expanded):
    assert expand(written) == expanded


@pytest.mark.parametrize("word", ["Ϧⲉⲛ", "ⲙ̀Ⲡ̀ϭⲟⲓⲥ", "ⲡⲉⲛⲟⲥ"])
def test_a_word_with_no_overline_is_returned_as_it_is(word):
    assert expand(word) == word


@pytest.mark.parametrize(
    "written",
    [
        "ⲡ\u0300ⲭ\u0305ⲥ\u0305",  # a jinkim on a letter of the abbreviated part
        "ⲡⲭ\u0300\u0305ⲥ\u0305",  # a jinkim and an overline on one letter
        "ⲡⲭ\u0305\u0300ⲥ\u0305",  # in either order
    ],
)
def test_jinkims_in_the_abbreviated_part_do_not_stop_it_matching(written):
    assert expand(written) == "ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ"


@pytest.mark.parametrize(
    "word",
    [
        "ⲡ̅ⲉⲛⲟ̅ⲥ̅",  # ⲡ̅ is overlined but comes before the matched ⲟ̅ⲥ̅
        "ⲟ̅ⲥ̅ⲟ̅ⲥ̅",  # only the last ⲟ̅ⲥ̅ is matched
    ],
)
def test_an_overlined_letter_outside_the_match_is_refused(word):
    with pytest.raises(TextError, match=re.escape(word)):
        expand(word)


@pytest.mark.parametrize(
    "word",
    [
        "ⲁ̅ⲃ̅",  # no entry ends with it
        "ⲡⲉⲛⲟⲥ̅",  # ⲥ̅ is overlined but ⲟ is not, so ⲟ̅ⲥ̅ does not match
        "ⲟ̅ⲥ̅ⲉ",  # an entry has to end the word
    ],
)
def test_an_overline_that_matches_no_entry_is_refused(word):
    with pytest.raises(TextError, match=re.escape(word)):
        expand(word)


def plain(*words):
    """Words that need no expanding."""
    return tuple(Word(word, word) for word in words)


def test_a_line_reads_as_its_words_with_abbreviations_expanded_and_the_full_stop_dropped():
    assert read_text("Ϧⲉⲛ Ⲡⲭ̅ⲥ̅ Ⲓⲏ̅ⲥ̅ ⲡⲉⲛⲟ̅ⲥ̅.") == (
        TextLine(
            "Ϧⲉⲛ Ⲡⲭ̅ⲥ̅ Ⲓⲏ̅ⲥ̅ ⲡⲉⲛⲟ̅ⲥ̅.",
            0,
            (
                Word("Ϧⲉⲛ", "Ϧⲉⲛ"),
                Word("Ⲡⲭ̅ⲥ̅", "Ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ"),
                Word("Ⲓⲏ̅ⲥ̅", "Ⲓⲏⲥⲟⲩⲥ"),
                Word("ⲡⲉⲛⲟ̅ⲥ̅", "ⲡⲉⲛϭⲟⲓⲥ"),
            ),
        ),
    )


def test_a_plus_and_a_colon_are_not_words_but_stay_in_the_line_text():
    assert read_text("+ Ϩⲟⲡⲱⲥ ⲛ̀ⲧⲉϥ:") == (TextLine("+ Ϩⲟⲡⲱⲥ ⲛ̀ⲧⲉϥ:", 0, plain("Ϩⲟⲡⲱⲥ", "ⲛ̀ⲧⲉϥ")),)


def test_punctuation_between_letters_splits_a_word_as_a_space_does():
    assert read_text("ⲁ,ⲃ;ⲅ.ⲇ:ⲉ")[0].words == plain("ⲁ", "ⲃ", "ⲅ", "ⲇ", "ⲉ")


def test_the_line_text_is_trimmed_at_its_ends_only():
    assert read_text("  ⲁ  ⲃ \t")[0].text == "ⲁ  ⲃ"


STANZAS = "ⲁ\nⲃ\n\nⲅ\n\n\nⲇ\n"


@pytest.mark.parametrize(
    "text",
    [STANZAS, "\n\n" + STANZAS + "\n\n"],
    ids=["no blank lines at the ends", "blank lines at the start and end"],
)
def test_stanzas_count_from_0_and_blank_lines_in_a_row_count_as_one(text):
    lines = read_text(text)

    assert [(line.text, line.stanza) for line in lines] == [("ⲁ", 0), ("ⲃ", 0), ("ⲅ", 1), ("ⲇ", 2)]


def test_a_line_of_spaces_is_a_blank_line():
    lines = read_text("ⲁ\n   \nⲃ")

    assert [(line.text, line.stanza) for line in lines] == [("ⲁ", 0), ("ⲃ", 1)]


def test_windows_line_endings_read_as_newlines():
    lines = read_text("ⲁ\r\nⲃ\r\n\r\nⲅ\r\n")

    assert [(line.text, line.stanza) for line in lines] == [("ⲁ", 0), ("ⲃ", 0), ("ⲅ", 1)]


@pytest.mark.parametrize("text", ["+", ":", "+ :", ".", "  +  \n"])
def test_a_line_with_no_words_is_dropped(text):
    assert read_text(text) == ()


@pytest.mark.parametrize(
    "text, stanzas",
    [
        ("ⲁ\n+\nⲃ", [0, 0]),  # it is not a blank line, so it ends no stanza
        ("ⲁ\n\n+\nⲃ", [0, 1]),  # and it does not undo the blank line before it
        ("ⲁ\n\n:\n\nⲃ", [0, 1]),  # blank lines either side of it make one break, not an empty stanza
    ],
)
def test_a_dropped_line_is_left_out_of_the_stanzas(text, stanzas):
    assert [line.stanza for line in read_text(text)] == stanzas


def test_decomposed_input_gives_the_same_lines_as_composed_input():
    # Coptic letters and marks never compose, so the ≠ is what NFC changes in this line.
    composed = "+ ⲙ̀Ⲡⲟ̅ⲥ̅ ⲁ≠ⲃ:"
    decomposed = unicodedata.normalize("NFD", composed)
    expected = (TextLine(composed, 0, (Word("ⲙ̀Ⲡⲟ̅ⲥ̅", "ⲙ̀Ⲡ̀ϭⲟⲓⲥ"), *plain("ⲁ", "ⲃ"))),)

    assert decomposed != composed
    assert read_text(composed) == expected
    assert read_text(decomposed) == expected


def test_letters_of_both_coptic_blocks_make_one_word():
    assert read_text("ϣⲁ")[0].words == plain("ϣⲁ")  # U+03E3 and U+2C81


def test_every_letter_of_the_second_block_is_a_letter():
    letters = "ϢϣϤϥϦϧϨϩϪϫϬϭϮϯ"  # U+03E2 to U+03EF

    assert read_text(letters)[0].words == plain(letters)


def test_the_first_and_last_letters_of_the_first_block_are_letters():
    letters = "Ⲁⳳ"  # U+2C80 and U+2CF3

    assert read_text(letters)[0].words == plain(letters)


@pytest.mark.parametrize("code", range(0x2CF9, 0x2D00), ids=lambda code: f"U+{code:04X}")
def test_the_coptic_punctuation_between_words_is_dropped(code):
    assert read_text(f"ⲁ{chr(code)}ⲃ")[0].words == plain("ⲁ", "ⲃ")


REFUSED = [
    pytest.param("ⲡⲉⲛnⲟⲩϯ", "U+006E", id="a Latin letter inside a word"),
    pytest.param("a", "U+0061", id="a Latin letter alone on its line"),
    pytest.param("ⲁα", "U+03B1", id="a Greek letter"),
    pytest.param("ϡ", "U+03E1", id="the Greek letter just below the second block"),
    pytest.param("ϰ", "U+03F0", id="the Greek letter just above the second block"),
    pytest.param("ب", "U+0628", id="an Arabic letter"),
    pytest.param("ⲁ 4", "U+0034", id="a digit"),
    pytest.param("٣", "U+0663", id="an Arabic-Indic digit"),
    pytest.param("ⲁ\u0301", "U+0301", id="another combining mark"),
    pytest.param("ⲁ\u2cef", "U+2CEF", id="a Coptic combining mark"),
    pytest.param("\u0300ⲁ", "U+0300", id="a mark at the start of a line"),
    pytest.param("ⲁ \u0305ⲃ", "U+0305", id="a mark after a space"),
    pytest.param("ⲁ:\u0300", "U+0300", id="a mark after punctuation"),
    pytest.param("ⲁ̅ⲃ̅", "ⲁ̅ⲃ̅", id="an abbreviation that is not in the table"),
    pytest.param("ⲡ̅ⲉⲛⲟ̅ⲥ̅", "ⲡ̅ⲉⲛⲟ̅ⲥ̅", id="an overline outside the abbreviation"),
]


@pytest.mark.parametrize("line, at_fault", REFUSED)
def test_text_that_cannot_be_read_is_refused_naming_its_line_and_what_is_at_fault(line, at_fault):
    with pytest.raises(TextError, match=r"line 2\b") as refused:
        read_text("ⲁ\n" + line)

    assert at_fault in str(refused.value)


@pytest.mark.parametrize("line", ["ⲁ\u200bⲃ", "ⲁ\u00adⲃ", "ⲁⲃ\u200b", "\u2060ⲁⲃ"], ids=["zero-width space", "soft hyphen", "trailing zero-width space", "word joiner"])
def test_an_invisible_formatting_character_is_refused_naming_the_line(line):
    with pytest.raises(TextError, match=r"line 2\b.*invisible"):
        read_text("ⲁ\n" + line)


@pytest.mark.parametrize("char", ["`", "\u00b4", "\u203e"], ids=["backtick", "acute accent", "overscore"])
def test_a_look_alike_of_a_mark_is_refused_and_the_right_mark_named(char):
    with pytest.raises(TextError, match=r"line 2\b.*looks like a jinkim or an overline.*U\+0300 or U\+0305"):
        read_text("ⲁ\nⲁ" + char + "ⲃ")


def test_an_unknown_abbreviation_says_where_to_add_it():
    with pytest.raises(TextError, match=r"add it to ABBREVIATIONS in hymnstring/text/words\.py and to RULES\.md rule 9"):
        read_text("ⲁ̅ⲃ̅")


def test_a_byte_order_mark_at_the_very_start_of_the_text_is_dropped():
    assert read_text("\ufeffⲁⲃ ⲅ\nⲇ") == read_text("ⲁⲃ ⲅ\nⲇ")
    assert read_text("\ufeffⲁⲃ")[0].text == "ⲁⲃ"


def test_a_byte_order_mark_anywhere_else_is_refused():
    with pytest.raises(TextError, match=r"line 2\b"):
        read_text("ⲁ\n\ufeffⲃ")


def test_the_line_number_in_a_refusal_counts_blank_and_dropped_lines_too():
    with pytest.raises(TextError, match=r"line 5\b"):
        read_text("ⲁ\n\n+\n\nⲃ4")


GAPS = " :.+\u2cfe"
RUNS = re.compile(f"[^{GAPS}]+")  # the words, since every character that is not a gap is a letter or a mark
# Random text is built from letters, abbreviations and stray marks, and from gaps and line breaks,
# with a few characters that cannot be read.
PIECES = list("ⲁⲃⲉⲙⲛⲡⲟⲥϣϯ") * 2 + ["Ⲡ", "Ϧ", "ⲟ̅ⲥ̅", "ⲡⲭ̅ⲥ̅", "ⲉ̅ⲑ̅ⲩ̅", "ⲁ̅ⲗ̅", "\u0300", "\u0305"]
NOISE = [" ", " ", "\n", "\n", "\n\n", "\n+\n", "\n:\n", "\n \n", ":", ".", "+"]
NOISE += ["\u2cfe", "a", "α", "7", "\u0301"]


def stanzas_of(text):
    """The stanza of each line that has a word, found by grouping the lines between blank ones."""
    stanzas, index = [], 0
    for blank, group in groupby(text.split("\n"), key=lambda line: not line.strip()):
        kept = 0 if blank else sum(1 for line in group if RUNS.search(line))
        stanzas += [index] * kept
        index += bool(kept)
    return stanzas


def random_text(rng):
    return "".join(rng.choice(PIECES if rng.random() < 0.7 else NOISE) for _ in range(rng.randint(1, 16)))


def test_arbitrary_text_is_read_or_refused_with_a_text_error():
    rng = random.Random(7)
    read = expanded = 0
    for _ in range(3000):
        text = random_text(rng)
        try:
            lines = read_text(text)
        except TextError:
            continue
        read += 1
        assert [line.stanza for line in lines] == stanzas_of(text)
        for line in lines:
            assert [word.written for word in line.words] == RUNS.findall(line.text)
            for word in line.words:
                assert ("\u0305" in word.written) == (word.letters != word.written)
                assert "\u0305" not in word.letters
                expanded += word.letters != word.written
    assert read >= 500
    assert expanded >= 100
