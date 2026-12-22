from fractions import Fraction as F

import pytest

from hymnstring.nodes.hazzat_interpreter.score import (
    PhraseScore,
    bracket_counts,
    join_change,
    matched_pairs,
    phrase_tokens,
    score_phrase,
    true_join_changes,
)
from hymnstring.notation import parse_hymn, parse_line


def _p(text, prefix="p1"):
    if text.startswith(("p1 ", "p2 ")):
        return parse_line(text)
    return parse_line(f"{prefix} ltr: {text}")


def _tokens(text):
    return phrase_tokens(_p(text))


@pytest.mark.parametrize(
    "a,b",
    [
        ("(1)x3", "1 1 1"),
        ("(1 ^ 1)x2", "1 ^ 1 v 1 ^ 1"),
        ("#1[2 ^ 1] 2", "2 ^ 1 2"),
        ("2 ! 2", "2 2"),
        (">2{* *}", "1 1"),
        ("2 .2 .2 2", "2 .4 2"),
        ("2 .2 !^ 2", "2 .2 ^ 2"),
        ("ⲁ:2 ^ (ⲁ):1", "ⲉ:2 ^ 1"),
        ("p2 ltr: v2 1 ^ 2", "p2 ltr: 1 ^ 2"),
    ],
)
def test_equivalent_writings_have_equal_tokens(a, b):
    assert _tokens(a) == _tokens(b)


@pytest.mark.parametrize(
    "a,b",
    [
        ("2 ^ 2", "2 !^ 2"),
        ("2 ^ 2", "2 ^2 2"),
        ("~2", "2"),
        (">1{* *}", "1 1"),
        ("2 2", "4"),
        ("2 .2 2", "2 2"),
    ],
)
def test_audible_differences_differ(a, b):
    assert _tokens(a) != _tokens(b)


def test_tokens_of_a_phrase():
    assert _tokens("ⲁ:2 ^ ~1 .2 v >1{* ^ *}") == (
        ("note", F(2)),
        ("move", False, 1),
        ("vibrato", F(1)),
        ("pause", F(2)),
        ("move", False, -1),
        ("fast", F(1, 2)),
        ("move", False, 1),
        ("fast", F(1, 2)),
    )


TRUE = "2 ^ 1 v 2 .2 4"


def _ms(score):
    return (score.matched, score.slots)


def test_score_counts():
    true = _p(TRUE)
    assert len(phrase_tokens(true)) == 7
    s = score_phrase(true, true)
    assert (s.matched, s.slots) == (7, 7)
    assert s.matched_by_type["move"] == 2 and s.true_by_type["move"] == 2
    assert _ms(score_phrase(_p("2 ^ 1 v 2 .2 2"), true)) == (6, 7)
    assert _ms(score_phrase(_p("2 ^ 1 v 2 .2"), true)) == (6, 7)
    assert _ms(score_phrase(_p("2 ^ 1 v 2 2 .2 4"), true)) == (7, 8)
    one = score_phrase(_p("1"), true)
    assert _ms(one) == (1, 7)
    assert isinstance(one, PhraseScore)


def test_one_token_phrase_scores_one_of_seven():
    # "1" is a note of length 1; the true phrase has a note of length 1
    assert _ms(score_phrase(_p("1"), _p(TRUE))) == (1, 7)


def test_moves_matched_only_counted_when_matched():
    s = score_phrase(_p("2 ^ 1 2 .2 4"), _p(TRUE))
    assert s.matched_by_type["move"] == 1 and s.true_by_type["move"] == 2


def test_matched_pairs_is_an_lcs_alignment():
    assert matched_pairs("abcd", "xbxd") == [(1, 1), (3, 3)]
    assert matched_pairs("", "abc") == []


def test_join_change():
    assert join_change(_p("p2 ltr: v2 1")) == -2
    assert join_change(_p("p2 ltr: = 1")) == 0
    assert join_change(_p("p2 ltr: ! 1")) == 0
    assert join_change(_p("1")) is None


def test_true_join_changes():
    hymn = parse_hymn("p1 ltr: 1 ^ 2\np2 ltr: v 1\np3 ltr: 2")
    assert true_join_changes(hymn) == [None, -1, 0]


def test_bracket_counts():
    assert bracket_counts(_p("#1[2 ^ 1] (1)x2 #1[2 ^ 1]")) == (2, 1)
