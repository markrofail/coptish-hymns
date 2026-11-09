import unicodedata

import pytest

import hymnstring.text.greek as greek
from hymnstring.text import GREEK_WORDS, PREFIXES, greek_stem

# Where the Greek stem starts, counting every character of the word as written, jinkims included (rules 23 and 24).
# Each index was counted by hand.
STEMS = [
    # rule 23's examples and the usual prefixes, with and without jinkims
    ("ⲛⲉⲛⲯⲩⲭⲏ", 3),  # ⲛⲉⲛ + ⲯⲩⲭⲏ
    ("ⲡⲓⲡ̀ⲛⲉⲩⲙⲁ", 2),  # ⲡⲓ + ⲡ̀ⲛⲉⲩⲙⲁ
    ("ϯⲑⲉⲟⲧⲟⲕⲟⲥ", 1),  # ϯ + ⲑⲉⲟⲧⲟⲕⲟⲥ
    ("ⲉⲣⲃⲟⲏⲑⲓⲛ", 2),  # ⲉⲣ + ⲃⲟⲏⲑⲓⲛ
    ("ⲡ̀ⲣⲟⲥⲉⲩⲭⲏ", 0),  # the ⲡ̀ belongs to the Greek word
    ("ⲛ̀ⲧⲉⲡ̀ⲣⲟⲥⲉ̀ⲩⲭⲏ", 4),  # ⲛ̀ⲧⲉ + ⲡ̀ⲣⲟⲥⲉ̀ⲩⲭⲏ: the prefix's jinkim is counted
    ("ⲇⲟⲝⲁ", 0),
    ("ⲁⲗⲗⲏⲗⲟⲩⲓⲁ", 0),  # a Hebrew word that came through the Greek liturgy
    ("ⲁⲙⲏⲛ", 0),
    ("ⲛ̀ⲁ̀ⲅⲁⲑⲟⲥ", 2),  # ⲛ̀ + ⲁ̀ⲅⲁⲑⲟⲥ
    ("ⲡⲉⲛⲅⲉⲛⲟⲥ", 3),  # ⲡⲉⲛ + ⲅⲉⲛⲟⲥ
    ("ⲙ̀ⲡⲁⲣⲑⲉⲛⲟⲥ", 2),  # ⲙ̀ + ⲡⲁⲣⲑⲉⲛⲟⲥ
    # rule 24: a Coptic ending on a Greek stem is Greek, so the stem is the whole of ⲁⲩⲗⲏⲟⲩ
    ("ⲛⲓⲁⲩⲗⲏⲟⲩ", 2),
    # prefixes stack: ⲉⲧ + ⲉⲣ + ⲡ̀ⲣⲉⲡⲓ
    ("ⲉ̀ⲧⲉⲣⲡ̀ⲣⲉⲡⲓ", 5),
    # a tense and its pronoun come before ⲉⲣ, and a jinkim may sit inside the stem
    ("ⲁⲓⲉⲣⲉ̀ⲡⲓⲑⲩⲙⲓⲛ", 4),  # ⲁⲓ + ⲉⲣ + ⲉ̀ⲡⲓⲑⲩⲙⲓⲛ (RULES.md's open questions)
    ("ⲉⲩⲉ̀ⲉⲣⲃⲟⲏ̀ⲑⲓⲛ", 6),  # ⲉⲩ + ⲉ̀ + ⲉⲣ + ⲃⲟⲏ̀ⲑⲓⲛ
    # rule 23: titles count, with or without a capital
    ("ⲭⲣⲓⲥⲧⲟⲥ", 0),
    ("Ⲭⲣⲓⲥⲧⲟⲥ", 0),
    ("ϯⲠⲁⲣⲑⲉⲛⲟⲥ", 1),
    ("ⲡⲉⲛⲤⲱⲧⲏⲣ", 3),
    # rule 9's two full spellings of Christ, whose ⲭ̀ is sung with the Greek kh (pi-ekh-ris-tos)
    ("ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ", 2),
    ("ⲭ̀ⲣⲓⲥⲧⲟⲥ", 0),
    # Greek words found while checking the hand-split lines, in words made up for the test
    ("ⲥⲱⲙⲁⲧⲓⲕⲱⲥ", 0),  # bodily
    ("ⲡⲉⲛⲛⲟⲩⲥ", 3),  # ⲡⲉⲛ + ⲛⲟⲩⲥ
    ("ⲡⲓⲛⲩⲙⲫⲓⲛ", 2),
    ("ⲥⲓ", 0),
    ("ⲇⲉ", 0),
    ("ⲁ̀ⲓ̀", 0),
    ("ⲛⲩⲛ", 0),
    ("ⲉ̀ⲱ̀ⲛⲁⲥ", 0),
    ("ⲟ̀ⲙⲟⲛⲟⲅⲉⲛⲏⲥ", 0),  # with the Greek article attached, as written in the hymn
    ("ⲡⲓⲫⲓⲗⲁⲛⲑⲣⲱⲡⲉ", 2),
    ("ⲭⲉⲣⲉ", 0),
    ("ⲡⲉⲛϩⲓⲣⲏⲛⲏ", 3),
    ("ⲏⲙⲁⲥ", 0),
    ("ⲧⲟⲩⲥ", 0),
    ("ⲛ̀ⲡⲁⲧⲣⲓ", 2),
    ("ⲛⲧⲉⲩⲓⲱ", 3),
    # rule 23: the vocative
    ("ⲱ̀", 0),
    ("Ⲱ̀", 0),
]

NOT_GREEK = [
    # Coptic words, and a name
    "Ⲧⲉⲛⲑⲏⲛⲟⲩ",
    "ⲛⲓϣⲏⲣⲓ",
    "ⲡⲓⲟⲩⲱⲓⲛⲓ",
    "ⲉⲑⲟⲩⲁⲃ",
    "Ⲙⲁⲣⲓⲁⲙ",  # a name
    "ⲡⲉⲛϭⲟⲓⲥ",
    "ϯⲟⲩⲣⲱ",
    # rule 23: proper names are not marked, with a prefix or without
    "Ⲓⲏⲥⲟⲩⲥ",
    "Ⲉⲙⲙⲁⲛⲟⲩⲏⲗ",
    "ⲛ̀ⲉⲙⲙⲁⲛⲟⲩⲏⲗ",
    # a name that ends in the Greek word ⲅⲁⲣ: only the listed prefixes may come before a Greek word, and ⲁ is not one
    "Ⲁⲅⲁⲣ",
    # the vocative is Greek only as a whole word, so no prefix may reach it
    "ⲁⲩⲱ",  # "and": ⲁⲩ is a tense prefix
    "ⲡⲓⲱ",  # made up: ⲡⲓ is an article
    # short Greek words count only on their own, since a prefix would make them match Coptic words
    "ⲛⲱ",
    "ⲁⲩⲥⲓ",
    "ⲁϥⲥⲓ",
    "ⲡⲁⲓ",
    "ⲛⲁⲓ",
]

# Greek words that must be listed, each in the forms given. The last two come from rules 24 and 23.
NAMED_GREEK_WORDS = """
    ⲁⲅⲁⲑⲟⲥ ⲁⲅⲓⲟⲥ ⲁⲅⲓⲁ ⲁⲅⲓⲱ ⲁⲅⲅⲉⲗⲟⲥ ⲁⲗⲏⲑⲓⲛⲟⲥ ⲁⲗⲏⲑⲓⲛⲏ ⲁⲗⲗⲏⲗⲟⲩⲓⲁ ⲁⲙⲏⲛ ⲁⲝⲓⲱⲙⲁ ⲃⲟⲏⲑⲓⲛ ⲅⲁⲣ
    ⲅⲉⲛⲟⲥ ⲇⲉ ⲇⲟⲝⲁ ⲇⲟⲝⲟⲗⲟⲅⲓⲁ ⲉⲡⲓⲑⲩⲙⲓⲛ ⲉⲩⲁⲅⲅⲉⲗⲓⲟⲛ ⲑⲉⲟⲧⲟⲕⲟⲥ ⲕⲁⲧⲁ ⲕⲩⲣⲓⲉ ⲙⲟⲛⲟⲅⲉⲛⲏⲥ ⲡⲁⲗⲓⲛ
    ⲡⲁⲣⲑⲉⲛⲟⲥ ⲡⲛⲉⲩⲙⲁ ⲡⲛⲉⲩⲙⲁⲧⲓ ⲡⲣⲉⲡⲓ ⲡⲣⲉⲥⲃⲉⲩⲓⲛ ⲡⲣⲟⲥⲉⲩⲭⲏ ⲡⲣⲟⲥⲧⲁⲧⲏⲥ ⲯⲩⲭⲏ ⲭⲣⲓⲥⲧⲟⲥ ϩⲟⲡⲱⲥ ⲥⲱⲧⲏⲣ
    ⲁⲩⲗⲏⲟⲩ ⲱ
""".split()

# Prefixes that must be listed: articles, possessives, of and to, the relative, the verb-maker and the noun-makers.
NAMED_PREFIXES = "ⲡⲓ ⲛⲓ ϯ ⲡ ⲧ ⲫ ⲑ ⲛ ⲡⲉⲛ ⲧⲉⲛ ⲛⲉⲛ ⲡⲉⲕ ⲡⲉϥ ⲧⲁ ⲡⲁ ⲙ ⲛⲧⲉ ⲉ ⲉⲧ ⲉⲣ ⲙⲉⲧ ⲣⲉϥ ⲟⲩ".split()


@pytest.mark.parametrize("word, stem", STEMS)
def test_the_stem_starts_where_the_rules_put_it(word, stem):
    assert greek_stem(word) == stem


@pytest.mark.parametrize("word", NOT_GREEK)
def test_a_word_that_is_not_greek_has_no_stem(word):
    assert greek_stem(word) is None


def test_every_greek_word_that_must_be_listed_is_listed():
    assert [word for word in NAMED_GREEK_WORDS if word not in GREEK_WORDS] == []


def test_every_prefix_that_must_be_listed_is_listed():
    assert [prefix for prefix in NAMED_PREFIXES if prefix not in PREFIXES] == []


def is_a_lowercase_coptic_letter(char):
    in_a_block = 0x2C80 <= ord(char) <= 0x2CFF or 0x03E2 <= ord(char) <= 0x03EF
    return in_a_block and unicodedata.category(char) == "Ll"


@pytest.mark.parametrize("entries", [GREEK_WORDS, PREFIXES], ids=["GREEK_WORDS", "PREFIXES"])
def test_the_lists_are_frozensets_of_lowercase_coptic_letters_with_no_marks(entries):
    assert isinstance(entries, frozenset)
    assert sorted(entry for entry in entries if not (entry and all(map(is_a_lowercase_coptic_letter, entry)))) == []


def test_the_shortest_prefix_that_leaves_a_greek_word_wins(monkeypatch):
    # Were ⲣⲟⲥⲉⲩⲭⲏ a Greek word too, the article ⲡ̀ would still belong to ⲡ̀ⲣⲟⲥⲉⲩⲭⲏ: the empty prefix is tried first.
    monkeypatch.setattr(greek, "GREEK_WORDS", frozenset({"ⲡⲣⲟⲥⲉⲩⲭⲏ", "ⲣⲟⲥⲉⲩⲭⲏ"}))
    assert greek_stem("ⲡ̀ⲣⲟⲥⲉⲩⲭⲏ") == 0
