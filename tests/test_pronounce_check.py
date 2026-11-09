import pytest

from hymnstring.contracts.text import Line, PreparedText, Sounds, Syllable, SyllableSound
from hymnstring.pronounce.check import CheckWord, Score, pick_words, score
from hymnstring.text.words import JINKIM


def build(words, sounds_by_word=None, greek=()):
    """Words are lists of syllable texts. Each syllable's sounds default to its letters."""
    syllables, sounds = [], []
    for word_index, word in enumerate(words):
        for text in word:
            index = len(syllables)
            syllables.append(
                Syllable(index=index, text=text, word_index=word_index, is_greek=word_index in greek, implied_vowel=None)
            )
            given = (sounds_by_word or {}).get(text, ("a",))
            sounds.append(
                SyllableSound(syllable_index=index, sounds=tuple(given), romanised="a", silent=(), added=())
            )
    line = Line(index=0, verse_index=0, text=" ".join("".join(w) for w in words),
                first_syllable=0, last_syllable=len(syllables) - 1, repeat_of=None)
    text = PreparedText(fingerprint="f", tradition="greco_bohairic", syllables=tuple(syllables), lines=(line,))
    return text, Sounds(tradition="greco_bohairic", syllables=tuple(sounds))


def picked(words, **kw):
    text, sounds = build(words, kw.pop("sounds_by_word", None), kw.pop("greek", ()))
    return pick_words([text], [sounds], kw.pop("reasons", {}), **kw)


def names(result):
    return [w.word for w in result]


def test_corrected_words_come_first_with_reasons():
    result = picked([["ⲁ"], ["ⲉ", "ⲉ"], ["ⲟ"]], reasons={"ⲟ": "because"}, n=3)
    assert names(result) == ["ⲟ", "ⲁ", "ⲉⲉ"]
    assert result[0].corrected and result[0].reason == "because"
    assert not result[1].corrected and result[1].reason is None


def test_word_fields():
    result = picked([["ⲁ", "ⲃ"]], sounds_by_word={"ⲁ": ("a",), "ⲃ": ("b", "a")})
    assert result == (CheckWord("ⲁⲃ", ("ⲁ", "ⲃ"), (("a",), ("b", "a")), "a-a", False, None),)


def test_each_outcome_gets_its_first_word():
    words = [["ⲁ"], ["ⲅⲉ"], ["ⲅⲉⲅⲉ"], ["ⲅⲁ"], ["ⲅⲅⲉ"]]
    sb = {"ⲅⲉ": ("g", "e"), "ⲅⲁ": ("ɣ", "a")}
    # the first word with g is ⲅⲉ and the first with ɣ is ⲅⲁ; ⲅⲅⲉ has neither of them first
    assert names(picked(words, sounds_by_word=sb, n=2)) == ["ⲅⲉ", "ⲅⲁ"]


def test_outcomes_are_picked_before_filler():
    words = [["ⲁ"], ["ⲉ"], ["ⲅⲉ"], ["ⲅⲁ"]]
    sb = {"ⲅⲉ": ("g", "e"), "ⲅⲁ": ("ɣ", "a")}
    assert names(picked(words, sounds_by_word=sb, n=2)) == ["ⲅⲉ", "ⲅⲁ"]


def test_missing_outcome_skipped():
    assert names(picked([["ⲁ"], ["ⲉ"]], n=5)) == ["ⲁ", "ⲉ"]


def test_upsilon_inside_ou_does_not_count():
    sb = {"ⲟⲩ": ("v",), "ⲛⲩ": ("v",)}
    assert names(picked([["ⲁ"], ["ⲟⲩ"], ["ⲛⲩ"]], sounds_by_word=sb, n=1)) == ["ⲛⲩ"]


def test_ou_and_hi_sequences_and_case():
    sb = {"Ⲟⲩ": ("u",), "ⲏⲓ": ("i",)}
    assert names(picked([["ⲁ"], ["Ⲟⲩ"], ["ⲏⲓ"]], sounds_by_word=sb, n=2)) == ["ⲏⲓ", "Ⲟⲩ"]  # ⲏⲓ has ⲓ, first in the outcome order


def test_jinkim_and_greek_words():
    jin = "ⲉ" + JINKIM
    result = picked([["ⲁ"], ["ⲉ"], [jin], ["ⲟ"]], greek={3}, n=3)
    assert names(result) == [jin, "ⲟ", "ⲁ"]


def test_distinct_deterministic_and_capped():
    words = [["ⲁ"], ["ⲁ"], ["ⲉ"], ["ⲉ"], ["ⲟ"]]
    first = picked(words, n=2)
    assert first == picked(words, n=2)
    assert names(first) == ["ⲁ", "ⲉ"]
    assert names(picked(words, n=200)) == ["ⲁ", "ⲉ", "ⲟ"]
    assert len(set(names(picked(words, n=200)))) == 3


def test_words_across_texts_in_order():
    t1, s1 = build([["ⲁ"]])
    t2, s2 = build([["ⲉ"], ["ⲁ"]])
    assert names(pick_words([t1, t2], [s1, s2], {})) == ["ⲁ", "ⲉ"]


WORDS = [CheckWord(w, (w,), (("a",),), "a", False, None) for w in ("ⲁ", "ⲃ", "ⲅ", "ⲇ")]


def test_score_counts():
    answers = {
        "ⲁ": {"verdict": "right", "correction": ""},
        "ⲃ": {"verdict": "wrong", "correction": "x"},
        "ⲅ": {"verdict": "unsure", "correction": ""},
        "ⲱ": {"verdict": "wrong", "correction": ""},
    }
    assert score(WORDS, answers) == Score(checked=2, matched=1, rate=0.5, wrong=("ⲃ",))


def test_score_nothing_checked():
    assert score(WORDS, {}) == Score(checked=0, matched=0, rate=None, wrong=())


def test_score_bad_verdict():
    with pytest.raises(ValueError, match="ⲁ"):
        score(WORDS, {"ⲁ": {"verdict": "maybe"}})
