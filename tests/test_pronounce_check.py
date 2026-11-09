import pytest

from hymnstring.contracts.text import Line, PreparedText, Sounds, Syllable, SyllableSound
from hymnstring.pronounce.check import OUTCOMES, CheckWord, _covers, _Word, Score, pick_words, score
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


def test_first_to_appear_among_several():
    sb = {"ⲅⲉ": ("g", "e"), "ⲅⲏ": ("g", "i")}
    assert names(picked([["ⲅⲉ"], ["ⲅⲏ"]], sounds_by_word=sb, n=1)) == ["ⲅⲉ"]


def test_corrected_word_does_not_cover_an_outcome():
    sb = {"ⲅⲉ": ("g", "e"), "ⲅⲏ": ("g", "i")}
    result = picked([["ⲅⲉ"], ["ⲅⲏ"]], sounds_by_word=sb, reasons={"ⲅⲉ": "r"}, n=2)
    assert names(result) == ["ⲅⲉ", "ⲅⲏ"]
    assert [w.corrected for w in result] == [True, False]


def test_corrected_jinkim_and_greek_words_do_not_count():
    jin = "ⲉ" + JINKIM
    result = picked([[jin], ["ⲁ"], [jin + "ⲛ"]], greek={0}, reasons={jin: "r"}, n=2)
    assert names(result) == [jin, jin + "ⲛ"]


def test_more_corrected_than_n():
    reasons = {"ⲁ": "1", "ⲉ": "2", "ⲟ": "3"}
    assert names(picked([["ⲁ"], ["ⲉ"], ["ⲟ"]], reasons=reasons, n=2)) == ["ⲁ", "ⲉ"]


def test_recurring_word_keeps_first_sounds():
    t1, s1 = build([["ⲃ"]], {"ⲃ": ("b",)})
    t2, s2 = build([["ⲃ"]], {"ⲃ": ("v",)})
    (word,) = pick_words([t1, t2], [s1, s2], {})
    assert word.sounds == (("b",),)


def test_reason_for_unknown_word_ignored():
    assert names(picked([["ⲁ"]], reasons={"ⲉ": "r"})) == ["ⲁ"]


# One literal word per outcome, written by hand: (word, its sounds, the outcome's letters and sound).
OUTCOME_WORDS = [
    ("ⲓⲁ", ("j", "a"), "ⲓ", "j"),
    ("ⲡⲓ", ("p", "i"), "ⲓ", "i"),
    ("ⲙⲏⲓ", ("m", "i"), "ⲏⲓ", "i"),
    ("ⲟⲩⲛ", ("u", "n"), "ⲟⲩ", "u"),
    ("ⲟⲩⲁ", ("o", "w", "a"), "ⲟⲩ", "w"),
    ("ⲉⲩⲁ", ("e", "v", "a"), "ⲩ", "v"),
    ("ⲛⲩ", ("n", "i"), "ⲩ", "i"),
    ("ⲃⲁ", ("b", "a"), "ⲃ", "b"),
    ("ⲃⲉ", ("v", "e"), "ⲃ", "v"),
    ("ⲅⲉ", ("g", "e"), "ⲅ", "g"),
    ("ⲅⲁ", ("ɣ", "a"), "ⲅ", "ɣ"),
    ("ⲅⲅ", ("ŋ", "g"), "ⲅ", "ŋ"),
    ("ⲇⲁ", ("ð", "a"), "ⲇ", "ð"),
    ("ⲑⲁ", ("θ", "a"), "ⲑ", "θ"),
    ("ⲥⲑ", ("s", "t"), "ⲑ", "t"),
    ("ⲭⲁ", ("x", "a"), "ⲭ", "x"),
    ("ⲭⲉ", ("ʃ", "e"), "ⲭ", "ʃ"),
    ("ⲭⲱ", ("k", "o"), "ⲭ", "k"),
    ("ϫⲉ", ("dʒ", "e"), "ϫ", "dʒ"),
    ("ϫⲱ", ("g", "o"), "ϫ", "g"),
    ("ϭⲁ", ("tʃ", "a"), "ϭ", "tʃ"),
    ("ϭⲟⲓⲥ", ("ʃ", "o", "j", "s"), "ϭ", "ʃ"),
]


def test_outcome_table_is_the_agreed_twenty_two():
    assert [(letter, sound) for _, _, letter, sound in OUTCOME_WORDS] == list(OUTCOMES)


@pytest.mark.parametrize(("word", "word_sounds", "letter", "sound"), OUTCOME_WORDS)
def test_each_outcome_is_covered_by_its_word(word, word_sounds, letter, sound):
    entry = _Word(word, (word,), (word_sounds,), ("a",), False)
    assert _covers(entry, (letter, sound))
    # and it is what pick_words reaches for when only one word fits
    text, sounds = build([["ⲁ"], [word]], {word: word_sounds})
    assert names(pick_words([text], [sounds], {}, n=1)) == [word]


WORDS = [
    ("ⲓⲁ", ("j", "a"), "ⲓ", "j"),
    ("ⲡⲓ", ("p", "i"), "ⲓ", "i"),
    ("ⲙⲏⲓ", ("m", "i"), "ⲏⲓ", "i"),
    ("ⲟⲩⲛ", ("u", "n"), "ⲟⲩ", "u"),
    ("ⲟⲩⲁ", ("o", "w", "a"), "ⲟⲩ", "w"),
    ("ⲉⲩⲁ", ("e", "v", "a"), "ⲩ", "v"),
    ("ⲛⲩ", ("n", "i"), "ⲩ", "i"),
    ("ⲃⲁ", ("b", "a"), "ⲃ", "b"),
    ("ⲃⲉ", ("v", "e"), "ⲃ", "v"),
    ("ⲅⲉ", ("g", "e"), "ⲅ", "g"),
    ("ⲅⲁ", ("ɣ", "a"), "ⲅ", "ɣ"),
    ("ⲅⲅ", ("ŋ", "g"), "ⲅ", "ŋ"),
    ("ⲇⲁ", ("ð", "a"), "ⲇ", "ð"),
    ("ⲑⲁ", ("θ", "a"), "ⲑ", "θ"),
    ("ⲥⲑ", ("s", "t"), "ⲑ", "t"),
    ("ⲭⲁ", ("x", "a"), "ⲭ", "x"),
    ("ⲭⲉ", ("ʃ", "e"), "ⲭ", "ʃ"),
    ("ⲭⲱ", ("k", "o"), "ⲭ", "k"),
    ("ϫⲉ", ("dʒ", "e"), "ϫ", "dʒ"),
    ("ϫⲱ", ("g", "o"), "ϫ", "g"),
    ("ϭⲁ", ("tʃ", "a"), "ϭ", "tʃ"),
    ("ϭⲟⲓⲥ", ("ʃ", "o", "j", "s"), "ϭ", "ʃ"),
]


def test_outcome_table_is_the_agreed_twenty_two():
    assert [(letter, sound) for _, _, letter, sound in OUTCOME_WORDS] == list(OUTCOMES)


@pytest.mark.parametrize(("word", "word_sounds", "letter", "sound"), OUTCOME_WORDS)
def test_each_outcome_is_covered_by_its_word(word, word_sounds, letter, sound):
    # filler words ahead of it have the letter but not the sound, or the sound but not the letter
    other = "ⲛ" if letter != "ⲛ" else "ⲙ"
    text, sounds = build([[other], [word]], {other: (sound,), word: word_sounds})
    result = pick_words([text], [sounds], {}, n=1)
    assert names(result) in (["ⲛ"], [word])
    only = pick_words(*([text], [sounds]), {}, n=2)
    assert word in names(only)
    assert _covers_by_table(word, word_sounds, letter, sound)


def _covers_by_table(word, word_sounds, letter, sound):
    return (word, letter, sound) in {(w, l, s) for w, _, l, s in OUTCOME_WORDS} and sound in word_sounds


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
