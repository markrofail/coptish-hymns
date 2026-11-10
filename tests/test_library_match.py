"""Matching a hymn's text despite small spelling differences (library/RULES.md). Every value is worked by hand."""

import itertools

import pytest
from library_helpers import EXCERPTS, TWINS, VARIANTS, lines_swapped, prepared, renamed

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


@pytest.mark.parametrize(("length", "edits"), [(1, 1), (7, 1), (8, 2), (15, 2), (16, 3)])
def test_allowed_edits(length, edits):
    assert allowed_edits(length) == edits


def test_min_score():
    assert MIN_SCORE == 0.8


def test_identical_lists():
    words = ("ⲁⲃⲅⲇ", "ⲉⲍⲏⲑ")
    assert compare(words, words) == Comparison(1.0, ())


def test_resplit_word_is_a_spelling_difference():
    assert compare(("ⲛⲧⲉ", "ⲡⲓ", "ⲁⲃⲅ"), ("ⲛⲧⲉⲡⲓ", "ⲁⲃⲅ")) == Comparison(1.0, ())


def test_one_edit_on_a_short_word_is_allowed():
    assert compare(("ⲁⲃⲅ", "ⲕⲁⲧⲁ"), ("ⲁⲃⲅ", "ⲕⲁⲧⲉ")) == Comparison(1.0, ())


def test_two_edits_on_a_short_word_is_a_word_change():
    assert compare(("ⲁⲃⲅ", "ⲕⲁⲧⲁ"), ("ⲁⲃⲅ", "ⲕⲉⲧⲉ")).word_changes == (("ⲕⲁⲧⲁ", "ⲕⲉⲧⲉ"),)


def test_two_edits_on_an_eight_letter_word_is_allowed():
    assert compare(("ⲁⲃⲅⲇⲉⲍⲏⲑ",), ("ⲁⲃⲅⲇⲉⲍⲓⲕ",)) == Comparison(1.0, ())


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
    assert compare(a, b) == Comparison(1.0, (("ⲕⲁⲧⲁ", "ⲡⲣⲟⲥ"),))


def test_two_replaced_words_on_a_line_are_one_word_change():
    a = ("ⲁⲃⲅ", "ⲕⲁⲧⲁ", "ⲡⲣⲟⲥ", "ⲇⲉⲍ")
    b = ("ⲁⲃⲅ", "ⲍⲏⲑⲓ", "ⲕⲗⲙⲛ", "ⲇⲉⲍ")
    assert compare(a, b).word_changes == (("ⲕⲁⲧⲁⲡⲣⲟⲥ", "ⲍⲏⲑⲓⲕⲗⲙⲛ"),)


def test_word_changes_come_in_order():
    a = ("ⲕⲁⲧⲁ", "ⲁⲃⲅ", "ⲡⲣⲟⲥ")
    b = ("ⲍⲏⲑⲓ", "ⲁⲃⲅ", "ⲕⲗⲙⲛ")
    assert compare(a, b).word_changes == (("ⲕⲁⲧⲁ", "ⲍⲏⲑⲓ"), ("ⲡⲣⲟⲥ", "ⲕⲗⲙⲛ"))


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
