import random
import re

import pytest

from hymnstring.text import Piece, TextError, split

# Every example in RULES.md rules 10 to 20, each as the split the rules give.
RULES_10_TO_20 = [
    # rule 11
    ("ⲁⲩⲕⲟⲥϥ", "ⲁⲩ ⲕⲟⲥϥ"),
    ("ⲉⲩⲓ̀ⲣⲓ", "ⲉ ⲩⲓ̀ ⲣⲓ"),
    # rule 12
    ("Ⲓⲁⲕⲱⲃ", "Ⲓⲁ ⲕⲱⲃ"),
    ("Ⲓⲏⲥⲟⲩⲥ", "Ⲓ ⲏ ⲥⲟⲩⲥ"),
    # rule 13
    ("ⲧⲉⲛϯϩⲟ", "ⲧⲉⲛ ϯ ϩⲟ"),
    ("ϯⲟⲩⲣⲱ", "ϯ ⲟⲩ ⲣⲱ"),
    # rule 14
    ("ⲛ̀ⲧⲉ", "ⲛ̀ ⲧⲉ"),
    ("ⲉ̀ⲡ̀ϣⲱⲓ", "ⲉ̀ ⲡ̀ ϣⲱⲓ"),
    ("ⲙ̀ⲡ̀ϭⲟⲓⲥ", "ⲙ̀ ⲡ̀ ϭⲟⲓⲥ"),
    # rule 16
    ("ϣⲱⲓ", "ϣⲱⲓ"),
    ("ⲙ̀ⲙⲏⲓ", "ⲙ̀ ⲙⲏⲓ"),
    ("ⲛⲁⲓ", "ⲛⲁⲓ"),
    ("ϭⲟⲓⲥ", "ϭⲟⲓⲥ"),
    ("ⲁⲗⲗⲏⲗⲟⲩⲓⲁ", "ⲁⲗ ⲗⲏ ⲗⲟⲩ ⲓ ⲁ"),
    ("ⲙⲁⲣⲓⲁⲙ", "ⲙⲁ ⲣⲓ ⲁⲙ"),
    # rule 17
    ("ⲁⲛⲓⲟⲩⲓ̀", "ⲁ ⲛⲓ ⲟⲩ ⲓ̀"),
    ("ⲡⲓⲉ̀ϩⲟⲟⲩ", "ⲡⲓ ⲉ̀ ϩⲟ ⲟⲩ"),
    ("ⲉϥⲉ̀ⲥ̀ⲙⲟⲩ", "ⲉ ϥⲉ̀ ⲥ̀ ⲙⲟⲩ"),
    # rule 18
    ("ⲛⲏⲉⲑⲟⲩⲁⲃ", "ⲛⲏ ⲉ ⲑⲟⲩ ⲁⲃ"),
    ("ⲉ̀ⲣⲱⲟⲩ", "ⲉ̀ ⲣⲱ ⲟⲩ"),
    ("ϯⲑⲉⲟⲧⲟⲕⲟⲥ", "ϯ ⲑⲉ ⲟ ⲧⲟ ⲕⲟⲥ"),
    ("ⲟⲩⲟⲛ", "ⲟⲩ ⲟⲛ"),
    # rule 20
    ("ⲛⲓϣⲏⲣⲓ", "ⲛⲓ ϣⲏ ⲣⲓ"),
    ("Ⲧⲉⲛⲑⲏⲛⲟⲩ", "Ⲧⲉⲛ ⲑⲏ ⲛⲟⲩ"),
    ("ⲡⲁⲣⲑⲉⲛⲟⲥ", "ⲡⲁⲣ ⲑⲉ ⲛⲟⲥ"),
    ("ⲇⲟⲝⲁ", "ⲇⲟ ⲝⲁ"),
    ("ⲁ̀ⲣⲉϫ̀ⲫⲟ", "ⲁ̀ ⲣⲉ ϫ̀ ⲫⲟ"),
    ("ⲛⲓⲁⲩⲗⲏⲟⲩ", "ⲛⲓ ⲁⲩ ⲗⲏ ⲟⲩ"),
]

FROM_THE_HYMNS = [
    ("Ⲧⲉⲛⲑⲏⲛⲟⲩ", "Ⲧⲉⲛ ⲑⲏ ⲛⲟⲩ"),
    ("ⲉ̀ⲡ̀ϣⲱⲓ", "ⲉ̀ ⲡ̀ ϣⲱⲓ"),
    ("ⲡⲓⲟⲩⲱⲓⲛⲓ", "ⲡⲓ ⲟⲩ ⲱⲓ ⲛⲓ"),
    ("ⲛ̀ⲉⲙⲙⲁⲛⲟⲩⲏⲗ", "ⲛ̀ ⲉⲙ ⲙⲁ ⲛⲟⲩ ⲏⲗ"),
    ("ⲛ̀ⲛⲁⲓϧⲓⲥⲓ", "ⲛ̀ ⲛⲁⲓ ϧⲓ ⲥⲓ"),
    ("ⲛⲓⲉ̀ⲃⲓⲁⲓⲕ", "ⲛⲓ ⲉ̀ ⲃⲓ ⲁⲓⲕ"),
    ("ⲛ̀ϯⲇⲟⲝⲟⲗⲟⲅⲓⲁ", "ⲛ̀ ϯ ⲇⲟ ⲝⲟ ⲗⲟ ⲅⲓ ⲁ"),
    ("ⲉⲩⲉ̀ⲉⲣⲃⲟⲏ̀ⲑⲓⲛ", "ⲉ ⲩⲉ̀ ⲉⲣ ⲃⲟ ⲏ̀ ⲑⲓⲛ"),
    ("ⲛ̀ⲧⲉϥⲉ̀ⲣϩ̀ⲙⲟⲧ", "ⲛ̀ ⲧⲉ ϥⲉ̀ⲣ ϩ̀ ⲙⲟⲧ"),
    ("ⲛⲓⲁⲩⲗⲏⲟⲩ", "ⲛⲓ ⲁⲩ ⲗⲏ ⲟⲩ"),
    ("ⲁⲗⲗⲏⲗⲟⲩⲓⲁ", "ⲁⲗ ⲗⲏ ⲗⲟⲩ ⲓ ⲁ"),
    ("ⲉⲑⲟⲩⲁⲃ", "ⲉ ⲑⲟⲩ ⲁⲃ"),
    ("Ⲓⲏⲥⲟⲩⲥ", "Ⲓ ⲏ ⲥⲟⲩⲥ"),
    ("Ⲓⲱⲁⲛⲛⲏⲥ", "Ⲓⲱ ⲁⲛ ⲛⲏⲥ"),
    ("ⲉ̀Ⲡ̀ϭⲟⲓⲥ", "ⲉ̀ Ⲡ̀ ϭⲟⲓⲥ"),
]

# Clauses of rules 10 to 20 that no example above pins, each split worked out by hand from RULES.md.
CLAUSES = [
    pytest.param("ⲁⲟⲩ", "ⲁ ⲟⲩ", id="ou is read as a unit, so after a it is not av"),
    pytest.param("ⲙⲏⲩ", "ⲙⲏⲩ", id="u after e-long is v"),
    pytest.param("ⲙⲉ̀ⲩ", "ⲙⲉ̀ⲩ", id="a jinkim on the e does not stop u being v"),
    pytest.param("ⲯⲩⲭⲏ", "ⲯⲩ ⲭⲏ", id="u after a consonant is a vowel"),
    pytest.param("ⲙⲱⲩ", "ⲙⲱ ⲩ", id="u after o-long is a vowel"),
    pytest.param("Ⲓⲥⲣⲁⲏⲗ", "Ⲓⲥ ⲣⲁ ⲏⲗ", id="i at the start before a consonant is a vowel, not y"),
    pytest.param("ⲡⲉⲛⲓⲱⲧ", "ⲡⲉⲛ ⲓⲱⲧ", id="y after a possessive prefix"),
    pytest.param("ⲙ̀ⲡⲉⲛⲓⲱⲧ", "ⲙ̀ ⲡⲉⲛ ⲓⲱⲧ", id="y after jinkim consonants then a prefix"),
    pytest.param("ⲛⲉⲛⲓⲟϯ", "ⲛⲉⲛ ⲓⲟ ϯ", id="y after ⲛⲉⲛ"),
    pytest.param("ⲡⲉⲕⲓⲱⲧ", "ⲡⲉⲕ ⲓⲱⲧ", id="y after ⲡⲉⲕ"),
    pytest.param("Ⲙⲁⲣⲓⲁⲙ", "Ⲙⲁ ⲣⲓ ⲁⲙ", id="a name that is no prefix keeps its vowel ⲓ"),
    pytest.param("Ⲥⲓⲱⲛ", "Ⲥⲓ ⲱⲛ", id="one consonant is no prefix"),
    pytest.param("ⲡⲉⲛⲓⲏⲥⲟⲩⲥ", "ⲡⲉ ⲛⲓ ⲏ ⲥⲟⲩⲥ", id="Iesous exception holds after a prefix"),
    pytest.param("ⲓⲏⲥⲟⲩⲥ", "ⲓ ⲏ ⲥⲟⲩⲥ", id="Iesous is the exception to rule 12 in lowercase"),
    pytest.param("ⲒⲎⲤⲞⲨⲤ", "Ⲓ Ⲏ ⲤⲞⲨⲤ", id="and in capitals"),
    pytest.param("ⲁⲛⲓⲟⲩⲓ", "ⲁ ⲛⲓ ⲟⲩ ⲓ", id="i never joins ou, even at the end of a word"),
    pytest.param("ⲁⲓⲉⲣⲉ̀ⲡⲓⲑⲩⲙⲓⲛ", "ⲁⲓ ⲉ ⲣⲉ̀ ⲡⲓ ⲑⲩ ⲙⲓⲛ", id="ai joins even with a vowel after it (the cantor, 2026-11-09)"),
    pytest.param("ⲛ̀Ⲓⲁⲕⲱⲃ", "ⲛ̀ Ⲓⲁ ⲕⲱⲃ", id="after a jinkim prefix the i is still y (the cantor, 2026-11-09)"),
    pytest.param("ⲙ̀Ⲫ̀ⲓⲱⲧ", "ⲙ̀ Ⲫ̀ ⲓⲱⲧ", id="y after two jinkim consonants"),
    pytest.param("ⲛ̀Ⲓⲏⲥⲟⲩⲥ", "ⲛ̀ Ⲓ ⲏ ⲥⲟⲩⲥ", id="the Iesous exception holds after a jinkim prefix"),
    pytest.param("ⲉ̀ⲓⲁ", "ⲉ̀ⲓ ⲁ", id="a jinkim vowel before the i does not make rule 12 fire, and rule 16 still joins"),
    pytest.param("ⲁⲓⲁ", "ⲁⲓ ⲁ", id="ai joins before a vowel"),
    pytest.param("ⲛ̀ⲓ̀ⲁ", "ⲛ̀ ⲓ̀ ⲁ", id="an i with its own jinkim is never y: a vowel centre of its own (rules 12, 14, 17)"),
    pytest.param("ⲡⲛ̀ⲓⲁ", "ⲡⲛ̀ ⲓ ⲁ", id="a plain consonant before the jinkim consonant stops rule 12"),
    pytest.param("ⲛ̀ⲓⲏⲥⲟⲩⲥ", "ⲛ̀ ⲓ ⲏ ⲥⲟⲩⲥ", id="the Iesous exception holds after a prefix, as an expanded abbreviation leaves it"),
    pytest.param("ⲟⲩⲓⲁ", "ⲟⲩ ⲓ ⲁ", id="i never joins ou, even before a vowel"),
    pytest.param("ⲡⲉⲓ", "ⲡⲉⲓ", id="ei is one syllable, the fifth pair of rule 16"),
    pytest.param("ⲙⲓⲓⲛ", "ⲙⲓ ⲓⲛ", id="i does not join another i"),
    pytest.param("ⲙⲩⲓⲛ", "ⲙⲩ ⲓⲛ", id="i does not join a vowel u"),
    pytest.param("ⲙⲁⲓ̀", "ⲙⲁ ⲓ̀", id="i with a jinkim does not join the vowel before it"),
    pytest.param("ⲙⲟ̀ⲩ", "ⲙⲟ̀ⲩ", id="a jinkim on the o of ou belongs to the vowel"),
    pytest.param("ⲙⲟⲩ̀", "ⲙⲟⲩ̀", id="a jinkim on the u of ou belongs to the vowel"),
    pytest.param("ⲥⲧⲁⲩⲣⲟⲥ", "ⲥⲧⲁⲩ ⲣⲟⲥ", id="consonants before the first centre all begin it"),
    pytest.param("ⲁⲛⲧϯⲁ", "ⲁⲛⲧ ϯ ⲁ", id="two consonants before ti both end the earlier syllable"),
    pytest.param("ⲁⲛⲧⲫ̀ⲁ", "ⲁⲛⲧ ⲫ̀ ⲁ", id="two consonants before a jinkim consonant do too"),
    pytest.param("Ϯⲑⲉⲟⲧⲟⲕⲟⲥ", "Ϯ ⲑⲉ ⲟ ⲧⲟ ⲕⲟⲥ", id="a capital ti is a syllable of its own"),
    pytest.param("ⲉⲙⲡⲣⲟⲥⲑⲉⲛ", "ⲉⲙⲡ ⲣⲟⲥ ⲑⲉⲛ", id="three consonants before a centre: the last begins it"),
    pytest.param("ⲚⲀⲒ", "ⲚⲀⲒ", id="capitals join as lowercase letters do"),
    pytest.param("ⲘⲈⲨ", "ⲘⲈⲨ", id="a capital u after e is a consonant, ending the word"),
    pytest.param("ⲁⲓⲱⲛ", "ⲁⲓ ⲱⲛ", id="an i between two vowels joins the one before"),
    pytest.param("ⲁⲓⲟⲩⲱϣ", "ⲁⲓ ⲟⲩ ⲱϣ", id="an i before ou joins the one before"),
    pytest.param("ⲃⲟⲏⲑⲉⲓⲁ", "ⲃⲟ ⲏ ⲑⲉⲓ ⲁ", id="an i before a vowel joins the e before it"),
    pytest.param("Ⲓⲟⲩⲇⲁⲥ", "Ⲓⲟⲩ ⲇⲁⲥ", id="a capital i at the start before ou is y"),
    pytest.param("Ⲓⲉⲣⲉⲙⲓⲁⲥ", "Ⲓⲉ ⲣⲉ ⲙⲓ ⲁⲥ", id="a capital i at the start before e is y"),
]

ALL_WORDS = [word for word, _ in RULES_10_TO_20 + FROM_THE_HYMNS] + [case.values[0] for case in CLAUSES]


def texts(word):
    return [piece.text for piece in split(word)]


@pytest.mark.parametrize("word, expected", RULES_10_TO_20 + FROM_THE_HYMNS)
def test_a_word_splits_into_the_syllables_the_rules_give(word, expected):
    assert texts(word) == expected.split()


@pytest.mark.parametrize("word, expected", CLAUSES)
def test_the_clauses_the_examples_leave_unpinned_split_as_the_rules_say(word, expected):
    assert texts(word) == expected.split()


@pytest.mark.parametrize("word", ALL_WORDS)
def test_the_pieces_joined_together_are_the_word_exactly(word):
    assert "".join(piece.text for piece in split(word)) == word


def test_the_implied_vowel_is_on_a_jinkim_consonant_and_never_on_a_jinkim_vowel():
    assert split("ⲛ̀ⲧⲉ") == (Piece("ⲛ̀", "ⲉ"), Piece("ⲧⲉ", None))
    assert split("ⲉ̀ⲡ̀ϣⲱⲓ") == (Piece("ⲉ̀", None), Piece("ⲡ̀", "ⲉ"), Piece("ϣⲱⲓ", None))


def test_a_capital_jinkim_consonant_has_the_implied_vowel_too():
    assert split("ⲉ̀Ⲡ̀ϭⲟⲓⲥ") == (Piece("ⲉ̀", None), Piece("Ⲡ̀", "ⲉ"), Piece("ϭⲟⲓⲥ", None))


def test_ti_is_a_syllable_of_its_own_with_no_implied_vowel():
    assert split("ⲧⲉⲛϯϩⲟ") == (Piece("ⲧⲉⲛ", None), Piece("ϯ", None), Piece("ϩⲟ", None))


def test_every_piece_of_a_longer_word_carries_its_own_implied_vowel():
    assert split("ⲛ̀ⲧⲉϥⲉ̀ⲣϩ̀ⲙⲟⲧ") == (
        Piece("ⲛ̀", "ⲉ"),
        Piece("ⲧⲉ", None),
        Piece("ϥⲉ̀ⲣ", None),
        Piece("ϩ̀", "ⲉ"),
        Piece("ⲙⲟⲧ", None),
    )


@pytest.mark.parametrize("word", ["ⲛⲧ", "Ϧⲧⲥ"])
def test_a_word_with_no_centre_is_refused_naming_the_word(word):
    with pytest.raises(TextError, match=re.escape(word)):
        split(word)


JINKIM = "\u0300"
# Random words are built from vowels, consonants and ϯ, in both cases, with a jinkim now and then.
RANDOM_LETTERS = list("ⲁⲉⲏⲓⲟⲱⲩⲛⲧⲙⲥⲣⲃϣϯ") + ["Ⲁ", "Ⲓ", "Ⲟ", "Ⲩ", "Ⲛ", "Ϧ", "Ϯ"]
HAS_A_CENTRE = re.compile("[ⲁⲉⲏⲓⲟⲱⲩϯⲀⲈⲎⲒⲞⲰⲨϮ\u0300]")  # a vowel, ϯ, or a jinkim


def random_word(rng):
    letters = [rng.choice(RANDOM_LETTERS) for _ in range(rng.randint(1, 10))]
    return "".join(letter + (JINKIM if rng.random() < 0.15 else "") for letter in letters)


def test_arbitrary_words_are_split_without_loss_or_refused_with_a_text_error():
    rng = random.Random(7)
    split_words = refused = 0
    for _ in range(3000):
        word = random_word(rng)
        if not HAS_A_CENTRE.search(word):
            with pytest.raises(TextError):
                split(word)
            refused += 1
            continue
        pieces = split(word)
        assert "".join(piece.text for piece in pieces) == word
        assert all(piece.text for piece in pieces)
        assert all(piece.implied_vowel in (None, "ⲉ") for piece in pieces)
        split_words += 1
    assert split_words >= 2000
    assert refused >= 50
