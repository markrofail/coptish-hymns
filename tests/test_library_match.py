"""Matching a hymn's text despite small spelling differences (library/RULES.md). Every value is worked by hand."""

import itertools
import random
import time

import pytest
from library_helpers import (
    EXCERPTS,
    TWINS,
    VARIANTS,
    dropped_middle_line,
    lines_swapped,
    prepared,
    renamed,
    typo_next_to,
)

from hymnstring.library import MIN_SCORE, Comparison, compare, same_hymn, skeleton
from hymnstring.library.match import allowed_edits, fold, levenshtein
from hymnstring.text import read_text
from hymnstring.text.prepare import compared_words


def matches(raw_a: str, raw_b: str) -> bool:
    return same_hymn(compare(skeleton(prepared(raw_a)), skeleton(prepared(raw_b))))


# Each row names the rule it covers.
FOLDS = [
    ("", ""),
    ("ⲁⲃⲅ", "ⲁⲃⲅ"),  # nothing to fold
    ("ⲉⲓⲣⲏⲛⲏ", "ⲓⲣⲓⲛⲓ"),  # ⲉⲓ to ⲓ, then each ⲏ to ⲓ
    ("ⲉⲏ", "ⲉⲓ"),  # ⲉⲏ is not ⲉⲓ until ⲏ is folded, and ⲉⲓ is replaced first
    ("ⲉⲉⲓ", "ⲉⲓ"),  # one pass: ⲉⲓ inside it becomes ⲓ and the first ⲉ stays
    ("ϯ", "ⲧⲓ"),
    ("ⲧϯ", "ⲧⲓ"),  # ⲧⲧⲓ, then the run of ⲧ collapses
    ("ⲱⲟ", "ⲟ"),  # ⲟⲟ collapses
    ("ⲁⲁⲁⲃⲃⲁ", "ⲁⲃⲁ"),  # a run collapses, a later ⲁ stays
    ("ⲧⲏϯⲱⲛⲛ", "ⲧⲓⲧⲓⲟⲛ"),  # ⲧⲓϯⲱⲛⲛ, ⲧⲓⲧⲓⲱⲛⲛ, ⲧⲓⲧⲓⲟⲛⲛ, then ⲛⲛ collapses
    ("ⲁⲗⲗⲏⲗⲟⲩⲓⲁ", "ⲁⲗⲓⲗⲟⲩⲓⲁ"),
    ("ⲡⲉⲛⲛⲟⲩϯ", "ⲡⲉⲛⲟⲩⲧⲓ"),
]


@pytest.mark.parametrize(("word", "folded"), FOLDS)
def test_fold(word, folded):
    assert fold(word) == folded


LEVENSHTEIN = [
    ("", "", 0),
    ("", "ⲁⲃ", 2),
    ("ⲁⲃ", "", 2),
    ("ⲕⲁⲧⲁ", "ⲕⲁⲧⲁ", 0),
    ("ⲁⲃⲅ", "ⲁⲅ", 1),  # one deletion
    ("ⲕⲁⲧ", "ⲕⲧⲁ", 2),  # a swap of neighbours costs two
    ("ⲁⲃ", "ⲅⲇ", 2),
    ("ⲕⲓⲧⲧⲉⲛ", "ⲥⲓⲧⲧⲓⲛⲅ", 3),  # ⲕ to ⲥ, ⲉ to ⲓ, and ⲅ added
    ("ⲙⲁⲣⲓⲁⲙ", "ⲙⲁⲣⲑⲁ", 2),  # ⲓ to ⲑ, and the last ⲙ dropped
]


@pytest.mark.parametrize(("a", "b", "edits"), LEVENSHTEIN)
def test_levenshtein(a, b, edits):
    assert levenshtein(a, b) == edits


# (a, b, limit, result): a distance above the limit comes back as limit + 1
LEVENSHTEIN_LIMITED = [
    ("ⲕⲁⲧⲁ", "ⲕⲁⲧⲁ", 0, 0),
    ("ⲁ", "ⲃ", 0, 1),
    ("ⲙⲁⲣⲓⲁⲙ", "ⲙⲁⲣⲑⲁ", 2, 2),  # within the limit: the distance itself
    ("ⲙⲁⲣⲓⲁⲙ", "ⲙⲁⲣⲑⲁ", 1, 2),
    ("ⲕⲁⲧⲁ", "ⲡⲣⲟⲥ", 1, 2),  # 4 edits
    ("ⲁⲃⲅ", "ⲁⲃⲅⲇⲉⲍ", 2, 3),  # the lengths differ by 3
    ("", "ⲁⲃ", 1, 2),
    ("ⲕⲓⲧⲧⲉⲛ", "ⲥⲓⲧⲧⲓⲛⲅ", 2, 3),  # 3 edits
    ("ⲕⲓⲧⲧⲉⲛ", "ⲥⲓⲧⲧⲓⲛⲅ", 3, 3),
]


@pytest.mark.parametrize(("a", "b", "limit", "result"), LEVENSHTEIN_LIMITED)
def test_levenshtein_with_a_limit(a, b, limit, result):
    assert levenshtein(a, b, limit) == result
    assert levenshtein(b, a, limit) == result


def _table_levenshtein(a: str, b: str) -> int:
    """The textbook table, one row per letter of a: the definition the fast method must agree with."""
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, start=1):
        row = [i]
        for j, y in enumerate(b, start=1):
            row.append(min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = row
    return previous[-1]


def test_levenshtein_agrees_with_the_table():
    rng = random.Random(8)
    for _ in range(3000):
        alphabet = "ⲁⲃⲅⲇ"[: rng.randint(1, 4)]  # few letters, so near misses are common
        a = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 10)))
        b = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 10)))
        edits = _table_levenshtein(a, b)
        assert levenshtein(a, b) == edits, (a, b)
        for limit in range(4):
            assert levenshtein(a, b, limit) == min(edits, limit + 1), (a, b, limit)


@pytest.mark.parametrize(("length", "edits"), [(1, 1), (7, 1), (8, 2), (15, 2), (16, 3)])
def test_allowed_edits(length, edits):
    assert allowed_edits(length) == edits


def test_min_score():
    assert MIN_SCORE == 0.8


def test_comparison_margins_default_to_none():
    assert Comparison(1.0, ()) == Comparison(1.0, (), spelling_margin=None, change_margin=None)


def test_identical_lists():
    words = ("ⲁⲃⲅⲇ", "ⲉⲍⲏⲑ")
    assert compare(words, words) == Comparison(1.0, ())


def test_resplit_word_is_a_spelling_difference():
    # ⲛⲧⲉ ⲡⲓ pairs with ⲛⲧⲉⲡⲓ: 0 edits on 5 letters, where 1 is allowed
    assert compare(("ⲛⲧⲉ", "ⲡⲓ", "ⲁⲃⲅ"), ("ⲛⲧⲉⲡⲓ", "ⲁⲃⲅ")) == Comparison(1.0, (), -1)


def test_one_edit_on_a_short_word_is_allowed():
    assert compare(("ⲁⲃⲅ", "ⲕⲁⲧⲁ"), ("ⲁⲃⲅ", "ⲕⲁⲧⲉ")) == Comparison(1.0, (), 0)


def test_two_edits_on_a_short_word_is_a_word_change():
    assert compare(("ⲁⲃⲅ", "ⲕⲁⲧⲁ"), ("ⲁⲃⲅ", "ⲕⲉⲧⲉ")) == Comparison(1.0, (("ⲕⲁⲧⲁ", "ⲕⲉⲧⲉ"),), None, 1)


def test_two_edits_on_an_eight_letter_word_is_allowed():
    assert compare(("ⲁⲃⲅⲇⲉⲍⲏⲑ",), ("ⲁⲃⲅⲇⲉⲍⲓⲕ",)) == Comparison(1.0, (), 0)


def test_dropped_word_costs_its_letters():
    a = ("ⲁⲃⲅⲇ", "ⲉⲍⲏⲑ", "ⲓⲕⲗⲙ", "ⲛⲝⲟⲡ", "ⲣⲥⲧⲩ")  # 20 letters
    b = ("ⲁⲃⲅⲇ", "ⲉⲍⲏⲑ", "ⲛⲝⲟⲡ", "ⲣⲥⲧⲩ")  # 16 letters
    assert compare(a, b) == Comparison(1 - 4 / 36, ())
    assert compare(b, a) == Comparison(1 - 4 / 36, ())


def test_added_word_on_one_side_only_list():
    assert compare((), ("ⲁⲃ",)) == Comparison(1 - 2 / 2, ())


def test_two_empty_lists():
    assert compare((), ()) == Comparison(1.0, ())


def test_name_swap_is_a_word_change():
    a = ("ⲁⲃⲅ", "ⲕⲁⲧⲁ", "ⲇⲉⲍ")
    b = ("ⲁⲃⲅ", "ⲡⲣⲟⲥ", "ⲇⲉⲍ")
    # no letter in common: 4 edits, where 1 is allowed
    assert compare(a, b) == Comparison(1.0, (("ⲕⲁⲧⲁ", "ⲡⲣⲟⲥ"),), None, 3)


def test_two_replaced_words_on_a_line_are_one_word_change():
    a = ("ⲁⲃⲅ", "ⲕⲁⲧⲁ", "ⲡⲣⲟⲥ", "ⲇⲉⲍ")
    b = ("ⲁⲃⲅ", "ⲍⲏⲑⲓ", "ⲕⲗⲙⲛ", "ⲇⲉⲍ")
    assert compare(a, b).word_changes == (("ⲕⲁⲧⲁⲡⲣⲟⲥ", "ⲍⲏⲑⲓⲕⲗⲙⲛ"),)


def test_word_changes_come_in_order():
    a = ("ⲕⲁⲧⲁ", "ⲁⲃⲅ", "ⲡⲣⲟⲥ")
    b = ("ⲍⲏⲑⲓ", "ⲁⲃⲅ", "ⲕⲗⲙⲛ")
    assert compare(a, b).word_changes == (("ⲕⲁⲧⲁ", "ⲍⲏⲑⲓ"), ("ⲡⲣⲟⲥ", "ⲕⲗⲙⲛ"))


# Rule 3 judges words, not whole regions.
# Doxologies-introduction, lines 7 to 10, with line 8 dropped and ⲭⲉⲣⲉ spelt ⲭⲁⲣⲉ.
BEFORE_THE_DROP = ("ⲉⲡϣⲟⲓ", "ϩⲁ", "ⲡⲉϣⲓⲣⲓ", "ⲙⲉⲛⲣⲓⲧ")  # 5 + 2 + 6 + 6 = 19 letters
DROPPED_STRETCH = ("ⲛⲧⲉϥⲭⲁ", "ⲛⲉⲛⲟⲃⲓ", "ⲛⲁⲛ", "ⲉⲃⲟⲗ")  # 6 + 6 + 3 + 4 = 19 letters
AFTER_THE_DROP = ("ⲑⲓⲉⲧⲁⲥⲙⲓⲥⲓ", "ⲛⲁⲛ", "ⲙⲡⲓⲟⲩⲟⲓⲛⲓ", "ⲛⲧⲁⲫⲙⲓ")  # 10 + 3 + 9 + 6 = 28 letters


def test_dropped_stretch_then_a_spelling_difference_is_the_same_hymn():
    a = BEFORE_THE_DROP + DROPPED_STRETCH + ("ⲭⲉⲣⲉ",) + AFTER_THE_DROP  # 19 + 19 + 4 + 28 = 70 letters
    b = BEFORE_THE_DROP + ("ⲭⲁⲣⲉ",) + AFTER_THE_DROP  # 19 + 4 + 28 = 51 letters
    # ⲭⲉⲣⲉ pairs with ⲭⲁⲣⲉ, 1 edit where 1 is allowed; only the 19 dropped letters count in the score
    expected = Comparison(1 - 19 / 121, (), 0)
    assert compare(a, b) == expected
    assert same_hymn(expected)
    assert compare(b, a) == expected


def test_resplit_right_after_a_dropped_stretch_is_the_same_hymn():
    a = ("ⲁⲃⲅⲇⲉ", "ⲣⲥⲧⲩⲫ", "ⲍⲑⲓⲕⲗ", "ⲙⲛⲝⲟⲡ", "ⲛⲧⲉ", "ⲡⲓ", "ⲭⲯⲟⲁⲃ", "ⲅⲇⲉⲍⲑ")  # 20 + 15 = 35 letters
    b = ("ⲁⲃⲅⲇⲉ", "ⲣⲥⲧⲩⲫ", "ⲛⲧⲉⲡⲓ", "ⲭⲯⲟⲁⲃ", "ⲅⲇⲉⲍⲑ")  # 20 + 5 = 25 letters
    # ⲛⲧⲉ ⲡⲓ pairs with ⲛⲧⲉⲡⲓ, 0 edits where 1 is allowed; ⲍⲑⲓⲕⲗ ⲙⲛⲝⲟⲡ is a dropped run of 10 letters
    expected = Comparison(1 - 10 / 60, (), -1)
    assert compare(a, b) == expected
    assert same_hymn(expected)


def test_three_adjacent_one_edit_words_are_the_same_hymn():
    a = ("ⲟⲩⲟϩ", "ⲁⲃⲅⲇⲉ", "ⲍⲑⲓⲕⲗ", "ⲙⲛⲝⲟⲡ", "ⲟⲩⲟϩ")
    b = ("ⲟⲩⲟϩ", "ⲁⲃϧⲇⲉ", "ⲍⲑϧⲕⲗ", "ⲙⲛϧⲟⲡ", "ⲟⲩⲟϩ")
    # each pair is 1 edit on 5 letters, where 1 is allowed
    expected = Comparison(1.0, (), 0)
    assert compare(a, b) == expected
    assert same_hymn(expected)


def test_close_name_next_to_a_spelling_difference_is_a_different_hymn():
    a = ("ⲭⲉⲣⲉ", "ⲧⲓⲡⲁⲣⲑⲉⲛⲟⲥ", "ⲙⲁⲣⲓⲁⲙ", "ⲧⲓⲑⲉⲟⲧⲟⲕⲟⲥ")
    b = ("ⲭⲉⲣⲉ", "ⲧⲓⲡⲁⲣⲇⲉⲛⲟⲥ", "ⲙⲁⲣⲑⲁ", "ⲧⲓⲑⲉⲟⲧⲟⲕⲟⲥ")
    # ⲧⲓⲡⲁⲣⲑⲉⲛⲟⲥ pairs with ⲧⲓⲡⲁⲣⲇⲉⲛⲟⲥ: 1 edit on 10 letters, where 2 are allowed.
    # ⲙⲁⲣⲓⲁⲙ against ⲙⲁⲣⲑⲁ is left: 2 edits on 6 letters, where 1 is allowed.
    expected = Comparison(1.0, (("ⲙⲁⲣⲓⲁⲙ", "ⲙⲁⲣⲑⲁ"),), -1, 1)
    assert compare(a, b) == expected
    assert not same_hymn(expected)


def test_margins_each_way():
    a = ("ⲟⲩⲟϩ", "ⲡⲁⲣⲑⲉⲛⲟⲥ", "ⲛⲉⲙ", "ⲉⲃⲟⲗ", "ϩⲁⲣⲟⲛ", "ⲉⲣⲟ", "ⲕⲁⲧⲁ", "ⲛⲁⲛ", "ⲙⲁⲣⲓⲁⲙ", "ⲛⲉ")
    b = ("ⲟⲩⲟϩ", "ⲡⲁⲣⲇⲉⲛⲟⲥ", "ⲛⲉⲙ", "ⲉⲃⲟⲗϩⲁⲣⲟⲛ", "ⲉⲣⲟ", "ⲡⲣⲟⲥ", "ⲛⲁⲛ", "ⲙⲁⲣⲑⲁ", "ⲛⲉ")
    # spelling: ⲡⲁⲣⲑⲉⲛⲟⲥ/ⲡⲁⲣⲇⲉⲛⲟⲥ 1 - 2 = -1, and ⲉⲃⲟⲗ ϩⲁⲣⲟⲛ/ⲉⲃⲟⲗϩⲁⲣⲟⲛ 0 - 2 = -2: the largest is -1
    # word changes: ⲕⲁⲧⲁ/ⲡⲣⲟⲥ 4 - 1 = 3, and ⲙⲁⲣⲓⲁⲙ/ⲙⲁⲣⲑⲁ 2 - 1 = 1: the smallest is 1
    assert compare(a, b) == Comparison(1.0, (("ⲕⲁⲧⲁ", "ⲡⲣⲟⲥ"), ("ⲙⲁⲣⲓⲁⲙ", "ⲙⲁⲣⲑⲁ")), -1, 1)
    assert compare(b, a) == Comparison(1.0, (("ⲡⲣⲟⲥ", "ⲕⲁⲧⲁ"), ("ⲙⲁⲣⲑⲁ", "ⲙⲁⲣⲓⲁⲙ")), -1, 1)


def test_a_tie_prefers_a_pair():
    # Pairing ⲕⲁⲧⲁ with ⲕⲁⲧⲉ first, or skipping ⲕⲁⲧⲉ to pair ⲕⲁⲧⲁ with ⲕⲁⲧⲟ, both skip 8 letters.
    # The pair comes first, so ⲡⲣⲟⲥ against ⲕⲁⲧⲟ is left: 4 edits, where 1 is allowed.
    assert compare(("ⲕⲁⲧⲁ", "ⲡⲣⲟⲥ"), ("ⲕⲁⲧⲉ", "ⲕⲁⲧⲟ")) == Comparison(1.0, (("ⲡⲣⲟⲥ", "ⲕⲁⲧⲟ"),), 0, 3)


def test_a_tie_prefers_skipping_a_word_of_a():
    # Skipping ⲡⲁⲣⲑⲉⲛⲟⲥ reaches the pair ⲉⲃⲟⲗϩⲁⲣ/ⲉⲃⲟⲗϩⲁⲣⲟⲛ (2 edits, 2 allowed: margin 0) and skips 8 + 8 letters.
    # Skipping ⲉⲃⲟⲗϩⲁⲣⲟⲛ reaches ⲡⲁⲣⲑⲉⲛⲟⲥ/ⲡⲁⲣⲇⲉⲛⲟⲥ (1 edit, 2 allowed: margin -1) and skips 9 + 7 letters.
    a = ("ⲡⲁⲣⲑⲉⲛⲟⲥ", "ⲉⲃⲟⲗϩⲁⲣ")  # 15 letters
    b = ("ⲉⲃⲟⲗϩⲁⲣⲟⲛ", "ⲡⲁⲣⲇⲉⲛⲟⲥ")  # 17 letters
    assert compare(a, b) == Comparison(1 - 16 / 32, (), 0)


@pytest.mark.parametrize(
    ("comparison", "same"),
    [
        (Comparison(1.0, ()), True),
        (Comparison(0.8, ()), True),
        (Comparison(0.79, ()), False),
        (Comparison(1.0, (("ⲁ", "ⲃ"),)), False),
        (Comparison(0.5, (("ⲁ", "ⲃ"),)), False),
    ],
)
def test_same_hymn(comparison, same):
    assert same_hymn(comparison) is same


def test_skeleton_ignores_marks_case_lines_and_stanzas():
    one = skeleton(prepared("Ⲡ̀ϭⲟⲓⲥ ⲛⲁⲛ\nⲙⲟⲓ"))
    other = skeleton(prepared("ⲡϭⲟⲓⲥ\n\nⲛⲁⲛ ⲙⲟⲓ"))
    assert one == other == ("ⲡϭⲟⲓⲥ", "ⲛⲁⲛ", "ⲙⲟⲓ")


def test_skeleton_expands_abbreviations_and_folds():
    assert skeleton(prepared("Ⲡⲭ̅ⲥ̅ ⲁⲗⲗⲏⲗⲟⲩⲓⲁ")) == ("ⲡⲓⲭⲣⲓⲥⲧⲟⲥ", "ⲁⲗⲓⲗⲟⲩⲓⲁ")


def test_skeleton_of_a_one_word_text():
    assert skeleton(prepared("ϯ")) == ("ⲧⲓ",)


@pytest.mark.parametrize("name", list(EXCERPTS))
def test_excerpt_sizes(name):
    assert len(EXCERPTS[name].split("\n")) == {"tenthino": 19, "doxologies-introduction": 17, "doxologies-conclusion": 14}[name]


@pytest.mark.parametrize("variant", list(VARIANTS))
@pytest.mark.parametrize("name", list(EXCERPTS))
def test_variant_is_the_same_hymn(name, variant):
    raw = EXCERPTS[name]
    changed = VARIANTS[variant](raw)
    assert changed != raw
    assert matches(raw, changed)


def test_swapped_abbreviations_expand_to_the_same_compared_word():
    for short, full in [("Ⲡ̅ⲟ̅ⲥ̅", "Ⲡ̀ϭⲟⲓⲥ"), ("Ⲓⲏ̅ⲥ̅", "Ⲓⲏⲥⲟⲩⲥ"), ("Ⲡⲭ̅ⲥ̅", "Ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ")]:
        (a,) = compared_words(read_text(short)[0].words)
        (b,) = compared_words(read_text(full)[0].words)
        assert a == b


@pytest.mark.parametrize("twin", list(TWINS))
def test_twin_is_a_different_hymn(twin):
    name, old, new = TWINS[twin]
    raw = EXCERPTS[name]
    changed = renamed(raw, old, new)
    assert changed != raw
    assert not matches(raw, changed)


MIDDLE_LINES = [(name, n) for name, raw in EXCERPTS.items() for n in range(1, len(raw.split("\n")) - 1)]


@pytest.mark.parametrize(("name", "n"), MIDDLE_LINES)
def test_dropped_line_next_to_a_typo_is_the_same_hymn(name, n):
    raw = EXCERPTS[name]
    dropped = dropped_middle_line(raw, n)
    changed = typo_next_to(dropped, n)
    assert len(dropped.split("\n")) == len(raw.split("\n")) - 1
    assert changed != dropped
    assert matches(raw, changed)


def test_typo_next_to_skips_words_it_cant_change_by_one_letter():
    # Line 0 is before line 1. ⲱ̀ has one letter and ⲑⲏⲉ̅ⲑ̅ⲩ̅ is an abbreviation. Ⲙⲁϯϩⲟ's third letter is ϯ, which
    # folds to ⲧⲓ, and ⲡⲉⲓⲱⲧ's is an ⲓ that folds into the ⲉ before it: each change would be 2 edits after folding.
    raw = "ⲁⲃⲅ\nⲱ̀ ⲑⲏⲉ̅ⲑ̅ⲩ̅ Ⲙⲁϯϩⲟ ⲡⲉⲓⲱⲧ ⲉⲑⲙⲉϩ"
    assert typo_next_to(raw, 1) == "ⲁⲃⲅ\nⲱ̀ ⲑⲏⲉ̅ⲑ̅ⲩ̅ Ⲙⲁϯϩⲟ ⲡⲉⲓⲱⲧ ⲉⲑⲕⲉϩ"


def _random_words(rng: random.Random, count: int, avoid: frozenset[str] = frozenset()) -> tuple[str, ...]:
    letters = "ⲁⲃⲅⲇⲉⲍⲑⲓⲕⲗⲙⲛⲝⲟⲡⲣⲥⲧⲩⲫⲭⲯϣϥϧϩϫϭ"
    words: dict[str, None] = {}
    while len(words) < count:
        word = "".join(rng.choice(letters) for _ in range(5))
        if word not in avoid:
            words[word] = None
    return tuple(words)


def test_two_long_lists_with_no_word_in_common_compare_quickly():
    rng = random.Random(2026)
    a = _random_words(rng, 1000)
    b = _random_words(rng, 1000, frozenset(a))
    assert len(set(a)) == len(set(b)) == 1000 and not set(a) & set(b)
    start = time.perf_counter()
    comparison = compare(a, b)
    assert time.perf_counter() - start < 1.0
    assert not same_hymn(comparison)


@pytest.mark.parametrize("other", [name for name in EXCERPTS if name != "tenthino"])
def test_tenthino_against_another_excerpt_compares_quickly(other):
    a, b = skeleton(prepared(EXCERPTS["tenthino"])), skeleton(prepared(EXCERPTS[other]))
    start = time.perf_counter()
    comparison = compare(a, b)
    assert time.perf_counter() - start < 0.2
    assert not same_hymn(comparison)


@pytest.mark.parametrize(("a", "b"), list(itertools.permutations(EXCERPTS, 2)))
def test_different_excerpts_differ(a, b):
    assert not matches(EXCERPTS[a], EXCERPTS[b])


@pytest.mark.parametrize(("name", "other"), list(zip(EXCERPTS, [*list(EXCERPTS)[1:], list(EXCERPTS)[0]], strict=True)))
def test_swapping_the_first_two_lines_is_a_different_hymn(name, other):
    raw = EXCERPTS[name]
    assert not matches(raw, lines_swapped(raw, EXCERPTS[other]))


FINGERPRINTS = {
    "tenthino": "sha256:a38985ef461e70b5db09cbc4da130118067846d3274f566bd47c2a624f9c2468",
    "doxologies-introduction": "sha256:0f9dd4bdea220e7032ca9994ac58512504afdcdae6ceb603b2c4b42d406b5ce1",
    "doxologies-conclusion": "sha256:d40d117b1fa92cda8ab123cbc4b80101cf075fdd793bc485311210a161f215b3",
}


@pytest.mark.parametrize("name", list(EXCERPTS))
def test_fingerprint_is_unchanged_by_the_rename(name):
    # taken from the code before `_compared` became `compared_words`
    assert prepared(EXCERPTS[name]).fingerprint == FINGERPRINTS[name]


def test_compared_words_are_expanded_lowercase_and_without_marks():
    words = read_text("Ⲉ̀Ⲡⲭ̅ⲥ̅ ⲛ̀ⲧⲉ")[0].words
    assert compared_words(words) == ("ⲉⲡⲓⲭⲣⲓⲥⲧⲟⲥ", "ⲛⲧⲉ")
